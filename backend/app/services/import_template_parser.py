"""Parse and validate platform import templates before row-level validation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, Set

import openpyxl
from sqlalchemy.orm import Session

from app.i18n import t
from app.models import FieldConfig, TableConfig


class ImportTemplateParseError(ValueError):
    pass


@dataclass
class ParsedImportTemplate:
    workbook: Any
    data_sheet: Any
    meta: dict
    meta_version: int
    warnings: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    export_fields: list[FieldConfig] = field(default_factory=list)
    import_fields: list[FieldConfig] = field(default_factory=list)
    field_name_map: dict[str, FieldConfig] = field(default_factory=dict)
    mapped_cols: Dict[int, str] = field(default_factory=dict)
    pk_fields: Set[str] = field(default_factory=set)
    pk_col_indices: list[int] = field(default_factory=list)
    real_header: list[Any] = field(default_factory=list)
    meta_data_row_count: int = 0


def _load_workbook(file_path: str):
    try:
        return openpyxl.load_workbook(file_path, data_only=True)
    except Exception as exc:
        raise ImportTemplateParseError(t("data_maintenance.file_parse_failed", error=str(exc))) from exc


def _read_meta(workbook) -> dict:
    if "_meta" not in workbook.sheetnames:
        raise ImportTemplateParseError(t("data_maintenance.not_platform_template"))

    meta_raw = workbook["_meta"].cell(row=1, column=1).value
    if not meta_raw:
        raise ImportTemplateParseError(t("data_maintenance.meta_empty"))

    try:
        return json.loads(meta_raw)
    except json.JSONDecodeError as exc:
        raise ImportTemplateParseError(t("data_maintenance.meta_format_error")) from exc


def _clean_header(values: list[Any]) -> list[Any]:
    header = [value for value in values if value is not None]
    while header and header[-1] == "":
        header.pop()
    return [value for value in header if value != "_操作"]


def parse_import_template(
    db: Session,
    file_path: str,
    table_config_id: int,
    table_config: TableConfig,
    fields: list[FieldConfig],
) -> ParsedImportTemplate:
    workbook = _load_workbook(file_path)
    meta = _read_meta(workbook)
    warnings: list[dict] = []
    errors: list[dict] = []

    if meta.get("table_config_id") != table_config_id:
        meta_ds_id = meta.get("datasource_id")
        meta_table_name = meta.get("table_name")
        soft_match = None
        if meta_ds_id and meta_table_name:
            soft_match = db.query(TableConfig).filter(
                TableConfig.datasource_id == meta_ds_id,
                TableConfig.table_name == meta_table_name,
                TableConfig.is_deleted == 0,
            ).first()
        if soft_match and soft_match.id == table_config_id:
            warnings.append({
                "row": 0,
                "field": "",
                "type": "table_id_remapped",
                "message": f"该模板对应的纳管表已重新配置（旧ID={meta.get('table_config_id')}，新ID={table_config_id}），请重新导出模板",
            })
        else:
            raise ImportTemplateParseError(
                t("data_maintenance.table_id_mismatch", expected=table_config_id, actual=meta.get("table_config_id"))
            )

    if meta.get("datasource_id") != table_config.datasource_id:
        raise ImportTemplateParseError(t("data_maintenance.datasource_id_mismatch"))

    meta_version = meta.get("config_version", 0)
    if table_config.strict_template_version and meta_version != table_config.config_version:
        raise ImportTemplateParseError(
            t(
                "data_maintenance.config_version_mismatch",
                template_ver=meta_version,
                current_ver=table_config.config_version,
            )
        )

    data_sheet = workbook["数据"] if "数据" in workbook.sheetnames else workbook.worksheets[0]
    header_row = _clean_header([cell.value for cell in data_sheet[1]])
    pk_fields = set(meta.get("primary_key_fields", []))

    import_fields = [field for field in fields if field.include_in_import or field.is_primary_key]
    export_fields = [field for field in fields if field.include_in_export]
    field_alias_to_name = {field.field_alias or field.field_name: field.field_name for field in export_fields}
    field_name_map = {field.field_name: field for field in fields}

    expected_aliases = meta.get("field_aliases") or [field.field_alias or field.field_name for field in export_fields]
    expected_col_count = len(expected_aliases)
    actual_col_count = len(header_row)
    if actual_col_count != expected_col_count:
        raise ImportTemplateParseError(
            t("data_maintenance.col_count_mismatch", expected=expected_col_count, actual=actual_col_count)
        )

    expected_field_codes = meta.get("field_codes") or [field.field_name for field in export_fields]
    mismatched_cols: list[str] = []
    for idx, (expected, actual) in enumerate(zip(expected_aliases, header_row)):
        if expected != actual:
            mismatched_cols.append(t("data_maintenance.col_name_mismatch", col=idx + 1, expected=expected, actual=actual))
    if mismatched_cols:
        code_mismatched = []
        if len(expected_field_codes) == len(header_row):
            for idx, (expected_code, actual) in enumerate(zip(expected_field_codes, header_row)):
                if expected_code != actual:
                    code_mismatched.append(
                        t("data_maintenance.col_name_mismatch", col=idx + 1, expected=expected_code, actual=actual)
                    )
            if not code_mismatched:
                mismatched_cols = []
        if mismatched_cols:
            raise ImportTemplateParseError("; ".join(mismatched_cols))

    real_header = _clean_header([cell.value for cell in data_sheet[1]])
    mapped_cols: Dict[int, str] = {}
    for idx, header in enumerate(real_header):
        if header in field_alias_to_name:
            mapped_cols[idx] = field_alias_to_name[header]
        elif header in field_name_map:
            mapped_cols[idx] = header

    mapped_field_names = set(mapped_cols.values())
    export_field_names = {field.field_name for field in export_fields}
    for field in import_fields:
        if field.field_name not in mapped_field_names and field.field_name in export_field_names:
            if field.is_primary_key:
                errors.append({
                    "row": 0,
                    "field": field.field_name,
                    "type": "field_missing",
                    "message": t("data_maintenance.pk_field_missing", field=field.field_name),
                })
            else:
                warnings.append({
                    "row": 0,
                    "field": field.field_name,
                    "type": "field_missing",
                    "message": t("data_maintenance.field_missing", field=field.field_name),
                })

    pk_col_indices = [idx for idx, field_name in mapped_cols.items() if field_name in pk_fields]

    return ParsedImportTemplate(
        workbook=workbook,
        data_sheet=data_sheet,
        meta=meta,
        meta_version=meta_version,
        warnings=warnings,
        errors=errors,
        export_fields=export_fields,
        import_fields=import_fields,
        field_name_map=field_name_map,
        mapped_cols=mapped_cols,
        pk_fields=pk_fields,
        pk_col_indices=pk_col_indices,
        real_header=real_header,
        meta_data_row_count=meta.get("data_row_count", 0),
    )
