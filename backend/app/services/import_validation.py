"""Row-level validation and diff generation for platform import templates."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, SystemSetting, TableConfig
from app.services.db_ops import exec_sql, qualified_table, quote_col
from app.services.import_template_parser import ParsedImportTemplate
from app.utils.format_engine import apply_format, build_format_map, clean_global, clean_thousands
from app.utils.remote_db import _connect, ssh_config_from_ds


class ImportValidationError(RuntimeError):
    pass


@dataclass
class ImportValidationResult:
    data_rows: list[dict]
    diff_rows: list[dict]
    new_rows: list[dict]
    errors: list[dict]
    warnings: list[dict]
    ai_warnings: list[dict] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return len(self.data_rows)

    @property
    def failed_rows(self) -> int:
        return len([row for row in self.data_rows if row["errors"]])

    @property
    def passed_rows(self) -> int:
        return self.total_rows - self.failed_rows

    @property
    def validation_status(self) -> str:
        if self.failed_rows == 0:
            return "success"
        return "failed" if self.passed_rows == 0 else "partial"


def load_cleaning_rules(db: Session) -> Optional[dict]:
    try:
        row = db.query(SystemSetting).filter(SystemSetting.setting_key == "cleaning_rules").first()
        return json.loads(row.setting_value) if row else None
    except Exception:
        return None


def validate_row_data(
    row_data: dict[str, Optional[str]],
    fields: list[FieldConfig],
    field_name_map: dict[str, FieldConfig],
    *,
    cleaning_rules: Optional[dict] = None,
    format_map: Optional[dict] = None,
    row_idx: int = 0,
) -> tuple[dict[str, Optional[str]], list[dict], list[dict]]:
    errors: list[dict] = []
    warnings: list[dict] = []
    cleaned: dict[str, Optional[str]] = {}

    for fname, str_val in row_data.items():
        if str_val is not None:
            str_val = clean_global(str_val, cleaning_rules)

        if str_val is not None and format_map and fname in format_map:
            if cleaning_rules is None or cleaning_rules.get("format_conversion", True):
                converted = apply_format(str_val, format_map[fname])
                if converted is not None:
                    str_val = converted

        fc = field_name_map.get(fname)
        if str_val and fc and fc.db_data_type:
            dtype = fc.db_data_type.lower()
            if any(marker in dtype for marker in ("int", "decimal", "numeric", "float", "double")):
                if cleaning_rules is None or cleaning_rules.get("thousands_separator", True):
                    str_val = clean_thousands(str_val)

        cleaned[fname] = str_val
        if not fc:
            continue

        if fc.is_required and not fc.is_primary_key and (str_val is None or str_val == ""):
            errors.append({
                "row": row_idx,
                "field": fname,
                "type": "required",
                "value": str_val,
                "message": t("data_maintenance.row_field_required", row=row_idx, field=fc.field_alias or fname),
            })

        if fc.max_length and str_val and len(str_val) > fc.max_length:
            errors.append({
                "row": row_idx,
                "field": fname,
                "type": "length",
                "value": str_val,
                "message": t(
                    "data_maintenance.row_field_too_long",
                    row=row_idx,
                    field=fc.field_alias or fname,
                    max_len=fc.max_length,
                ),
            })

        if str_val and fc.db_data_type:
            _validate_data_type(errors, row_idx, fname, str_val, fc)

        if fc.enum_options_json and str_val:
            try:
                options = json.loads(fc.enum_options_json)
                if isinstance(options, list) and str_val not in options:
                    errors.append({
                        "row": row_idx,
                        "field": fname,
                        "type": "enum",
                        "value": str_val,
                        "message": t("data_maintenance.row_field_not_in_enum", row=row_idx, field=fc.field_alias or fname),
                    })
            except json.JSONDecodeError:
                pass

    return cleaned, errors, warnings


def validate_import_rows_and_diff(
    db: Session,
    parsed_template: ParsedImportTemplate,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    *,
    include_ai_validation: bool = True,
) -> ImportValidationResult:
    errors = list(parsed_template.errors)
    warnings = list(parsed_template.warnings)
    field_name_map = parsed_template.field_name_map
    mapped_cols = parsed_template.mapped_cols
    pk_fields = parsed_template.pk_fields
    pk_col_indices = parsed_template.pk_col_indices

    cleaning_rules = load_cleaning_rules(db)
    format_map = _build_format_map(datasource, table_config, fields, datasource_password)
    auto_pk_counter = _get_auto_pk_counter(datasource, table_config, fields, pk_fields, datasource_password)

    data_rows: list[dict] = []
    seen_pks: dict[str, int] = {}
    auto_pk_field = _single_auto_int_pk(fields, pk_fields)

    for row_idx in range(2, parsed_template.data_sheet.max_row + 1):
        row_cells = [
            parsed_template.data_sheet.cell(row=row_idx, column=col_idx + 1).value
            for col_idx in range(len(parsed_template.real_header))
        ]
        if all(cell is None or str(cell).strip() == "" for cell in row_cells):
            continue

        raw_data: dict[str, Optional[str]] = {}
        for col_i, fname in mapped_cols.items():
            value = row_cells[col_i] if col_i < len(row_cells) else None
            raw_data[fname] = str(value).strip() if value is not None else None

        row_data, row_errors, row_warnings = validate_row_data(
            raw_data,
            fields,
            field_name_map,
            cleaning_rules=cleaning_rules,
            format_map=format_map,
            row_idx=row_idx,
        )

        pk_vals = tuple(row_data.get(mapped_cols[i], "") for i in pk_col_indices)
        pk_key = "|".join(str(value) for value in pk_vals)
        if any(value is None or value == "" for value in pk_vals):
            if auto_pk_field:
                auto_pk_counter += 1
                auto_value = str(auto_pk_counter)
                for col_i in pk_col_indices:
                    row_data[mapped_cols[col_i]] = auto_value
                pk_vals = (auto_value,)
                pk_key = auto_value
            else:
                row_errors.append({
                    "row": row_idx,
                    "field": ",".join(pk_fields),
                    "type": "pk_empty",
                    "value": pk_key,
                    "message": t("data_maintenance.row_pk_empty", row=row_idx),
                })

        if pk_key in seen_pks:
            row_errors.append({
                "row": row_idx,
                "field": ",".join(pk_fields),
                "type": "duplicate",
                "value": pk_key,
                "message": t("data_maintenance.row_pk_duplicate", row=row_idx, dup_row=seen_pks[pk_key]),
            })
        else:
            seen_pks[pk_key] = row_idx

        data_rows.append({
            "row_num": row_idx,
            "data": row_data,
            "errors": row_errors,
            "warnings": row_warnings,
            "pk_key": pk_key,
        })
        errors.extend(row_errors)
        warnings.extend(row_warnings)

    diff_rows, new_rows = _generate_diff(
        data_rows,
        parsed_template,
        table_config,
        datasource,
        fields,
        datasource_password,
        errors,
    )
    ai_warnings = _run_ai_validation(db, datasource, table_config, fields, data_rows) if include_ai_validation else []

    return ImportValidationResult(
        data_rows=data_rows,
        diff_rows=diff_rows,
        new_rows=new_rows,
        errors=errors,
        warnings=warnings,
        ai_warnings=ai_warnings,
    )


def _validate_data_type(errors: list[dict], row_idx: int, fname: str, value: str, field: FieldConfig) -> None:
    dtype = field.db_data_type.lower()
    if any(marker in dtype for marker in ("int", "bigint", "smallint", "tinyint")):
        try:
            int(value)
        except ValueError:
            errors.append({
                "row": row_idx,
                "field": fname,
                "type": "data_type",
                "value": value,
                "message": t("data_maintenance.row_field_expect_int", row=row_idx, field=field.field_alias or fname),
            })
    elif any(marker in dtype for marker in ("decimal", "numeric", "float", "double", "real")):
        try:
            float(value)
        except ValueError:
            errors.append({
                "row": row_idx,
                "field": fname,
                "type": "data_type",
                "value": value,
                "message": t("data_maintenance.row_field_expect_number", row=row_idx, field=field.field_alias or fname),
            })
    elif any(marker in dtype for marker in ("date", "time", "timestamp", "datetime")):
        from dateutil import parser as date_parser

        try:
            date_parser.parse(value)
        except (ValueError, OverflowError):
            errors.append({
                "row": row_idx,
                "field": fname,
                "type": "data_type",
                "value": value,
                "message": t(
                    "data_maintenance.row_field_expect_date",
                    row=row_idx,
                    field=field.field_alias or fname,
                    value=value,
                ),
            })


def _single_auto_int_pk(fields: list[FieldConfig], pk_fields: set[str]) -> Optional[FieldConfig]:
    if len(pk_fields) != 1:
        return None
    pk_name = next(iter(pk_fields))
    field = next((item for item in fields if item.field_name == pk_name), None)
    if field and any(marker in (field.db_data_type or "").lower() for marker in ("int", "bigint", "smallint", "serial")):
        return field
    return None


def _get_auto_pk_counter(
    datasource: DatasourceConfig,
    table_config: TableConfig,
    fields: list[FieldConfig],
    pk_fields: set[str],
    password: str,
) -> int:
    pk_field = _single_auto_int_pk(fields, pk_fields)
    if not pk_field:
        return 0
    conn = None
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            password,
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        exec_sql(cur, datasource.db_type, f"SELECT MAX({quote_col(datasource.db_type, pk_field.field_name)}) FROM {qt}", [])
        db_max = cur.fetchone()[0]
        return int(db_max or 0)
    except Exception:
        return 0
    finally:
        if conn:
            conn.close()


def _build_format_map(
    datasource: DatasourceConfig,
    table_config: TableConfig,
    fields: list[FieldConfig],
    password: str,
) -> dict:
    conn = None
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            password,
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        cols_sql = ", ".join(quote_col(datasource.db_type, field.field_name) for field in fields)
        exec_sql(cur, datasource.db_type, f"SELECT {cols_sql} FROM {qt}", [])
        sample_rows = cur.fetchmany(20)
        sample_data: dict[str, list[str]] = {field.field_name: [] for field in fields}
        for row in sample_rows:
            for idx, field in enumerate(fields):
                if idx < len(row) and row[idx] is not None:
                    sample_data[field.field_name].append(str(row[idx]))
        return build_format_map(fields, sample_data)
    except Exception:
        return {}
    finally:
        if conn:
            conn.close()


def _generate_diff(
    data_rows: list[dict],
    parsed_template: ParsedImportTemplate,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    password: str,
    errors: list[dict],
) -> tuple[list[dict], list[dict]]:
    diff_rows: list[dict] = []
    new_rows: list[dict] = []
    if not data_rows or all(row["errors"] for row in data_rows):
        return diff_rows, new_rows

    export_fields = parsed_template.export_fields
    all_field_names = [field.field_name for field in export_fields]
    pk_fields = parsed_template.pk_fields
    conn = None
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            password,
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        cols_sql = ", ".join(quote_col(datasource.db_type, col) for col in all_field_names)
        exec_sql(cur, datasource.db_type, f"SELECT {cols_sql} FROM {qt}", [])
        db_rows = cur.fetchall()
    except Exception as exc:
        raise ImportValidationError(t("data_maintenance.query_original_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()

    pk_field_indices = [all_field_names.index(pk) for pk in pk_fields if pk in all_field_names]
    db_pk_map: dict[str, dict[str, Optional[str]]] = {}
    for db_row in db_rows:
        pk_val = "|".join(str(db_row[idx]) if db_row[idx] is not None else "" for idx in pk_field_indices)
        db_pk_map[pk_val] = {
            field_name: str(db_row[idx]) if db_row[idx] is not None else None
            for idx, field_name in enumerate(all_field_names)
        }

    db_all_pk_set = set(db_pk_map.keys())
    meta_blank_start = parsed_template.meta.get("blank_row_start", 2 + parsed_template.meta_data_row_count)

    for row in data_rows:
        if row["errors"]:
            continue
        pk_key = row["pk_key"]
        row_num = row["row_num"]
        if row_num < meta_blank_start and pk_key not in db_all_pk_set:
            data_row_index = row_num - 2
            original_pk_hint = "未知"
            if 0 <= data_row_index < len(db_rows):
                original_pk_hint = "|".join(
                    str(db_rows[data_row_index][idx]) if db_rows[data_row_index][idx] is not None else ""
                    for idx in pk_field_indices
                )
            row["errors"].append({
                "row": row_num,
                "field": ",".join(pk_fields),
                "type": "pk_modified",
                "value": pk_key,
                "message": t("data_maintenance.row_pk_modified", row=row_num, old_val=original_pk_hint, new_val=pk_key),
            })
            errors.append(row["errors"][-1])

    editable_fields = [field for field in fields if field.is_editable and field.include_in_import]
    for row in data_rows:
        if row["errors"]:
            continue
        pk_key = row["pk_key"]
        if pk_key not in db_all_pk_set:
            if table_config.allow_insert_rows:
                new_rows.append({
                    "row_num": row["row_num"],
                    "data": row["data"],
                    "pk_key": pk_key,
                    "change_type": "insert",
                })
                for field in export_fields:
                    new_val = row["data"].get(field.field_name)
                    if new_val is not None and new_val != "":
                        diff_rows.append({
                            "row_num": row["row_num"],
                            "pk_key": pk_key,
                            "field_name": field.field_name,
                            "field_alias": field.field_alias or field.field_name,
                            "old_value": None,
                            "new_value": new_val,
                            "status": "new",
                            "change_type": "insert",
                        })
            else:
                row["errors"].append({
                    "row": row["row_num"],
                    "field": ",".join(pk_fields),
                    "type": "pk_not_found",
                    "value": pk_key,
                    "message": t("data_maintenance.row_pk_not_in_db_no_insert", row=row["row_num"], pk=pk_key),
                })
                errors.append(row["errors"][-1])
            continue

        original = db_pk_map[pk_key]
        for field in editable_fields:
            new_val = row["data"].get(field.field_name)
            old_val = original.get(field.field_name)
            if new_val != old_val:
                diff_rows.append({
                    "row_num": row["row_num"],
                    "pk_key": pk_key,
                    "field_name": field.field_name,
                    "field_alias": field.field_alias or field.field_name,
                    "old_value": old_val,
                    "new_value": new_val,
                    "status": "changed",
                    "change_type": "update",
                })

    return diff_rows, new_rows


def _run_ai_validation(
    db: Session,
    datasource: DatasourceConfig,
    table_config: TableConfig,
    fields: list[FieldConfig],
    data_rows: list[dict],
) -> list[dict]:
    try:
        from app.ai.ai_engine import AIEngine
        from app.routers.ai_validate import (
            _get_validate_config,
            _run_cross_field_checks,
            _run_duplicate_checks,
            _run_format_checks,
            _run_outlier_checks,
            _sample_historical_data,
        )

        ai_engine = AIEngine(db)
        if not ai_engine.is_enabled or not ai_engine.is_feature_enabled("data_validate"):
            return []

        validate_config = _get_validate_config(db)
        skip_fields_set = set(validate_config.get("skip_fields", []))
        sample_size = validate_config.get("history_sample_size", 1000)
        hist_data = _sample_historical_data(datasource, table_config, fields, sample_size)
        if not hist_data:
            return []

        import_data: list[dict[str, Any]] = []
        for row in data_rows:
            if not row["errors"]:
                item = dict(row["data"])
                item["_row_num"] = row["row_num"]
                import_data.append(item)
        if not import_data:
            return []

        warnings: list[dict] = []
        warnings.extend(_run_outlier_checks(import_data, hist_data, fields, validate_config, skip_fields_set))
        warnings.extend(_run_format_checks(import_data, hist_data, fields, skip_fields_set))
        warnings.extend(_run_duplicate_checks(import_data, hist_data, fields, skip_fields_set))
        warnings.extend(_run_cross_field_checks(import_data, fields, skip_fields_set))
        return warnings
    except Exception:
        return []
