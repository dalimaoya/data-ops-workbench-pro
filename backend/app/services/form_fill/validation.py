"""Submission payload preparation + field validation (designer & legacy).
Depends only on _common; the form_design/form_validation back-edge stays lazy
(inside _prepare_designer_submission) to avoid a top-level import cycle."""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import (
    ProjectForm,
)
from app.i18n import t

from ._common import (
    FormFillError,
    _is_empty,
    _json_loads,
)


def _prepare_submission_payload(
    db: Session,
    *,
    form_id: int,
    data: dict[str, Any],
    validation_result: Optional[dict[str, Any]],
    block_invalid: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    # P1: designer-mode forms validate via the field-rule engine; legacy schema-mode
    # forms fall through to the unchanged path below (byte-for-byte identical behavior).
    if form.current_version_id and form.design_mode == "designer":
        return _prepare_designer_submission(db, form, data or {}, validation_result, block_invalid)
    schema = _json_loads(form.form_schema_json, {})
    prepared_data = _normalize_submission_data(schema, data or {})
    validation = _validate_submission_data(schema, prepared_data)
    if validation_result:
        validation["external_validation"] = validation_result
    diff = _build_submission_preview(schema, prepared_data, validation)
    if block_invalid and not validation.get("valid", False):
        errors = validation.get("errors") or []
        first_error = errors[0].get("message") if errors else "请检查必填项和字段格式"
        raise FormFillError(t("form_fill.submission_validation_failed", error=first_error), 400)
    return prepared_data, validation, diff


def _prepare_designer_submission(
    db: Session,
    form: ProjectForm,
    data: dict[str, Any],
    validation_result: Optional[dict[str, Any]],
    block_invalid: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Designer-mode submission: apply defaults + validate via the field-rule engine.

    Incoming `data` is keyed by field_key; prepared_data is re-keyed by the physical
    column (db_mapping_field) so the downstream writeback path is unchanged.
    """
    from app.services import form_validation
    from app.services.form_design import load_active_field_rules

    fields, rules = load_active_field_rules(db, form)
    if not fields:
        raise FormFillError(t("form_fill.design_no_fields"), 400)

    enriched = form_validation.apply_defaults(fields, data)
    validation = form_validation.validate_row(fields, rules, enriched)
    if validation_result:
        validation["external_validation"] = validation_result

    key_to_col = {f["field_key"]: f["db_mapping_field"] for f in fields}
    prepared_data: dict[str, Any] = {}
    for field in fields:
        key = field["field_key"]
        if key in enriched:
            value = enriched[key]
            prepared_data[key_to_col[key]] = None if value == "" else value

    diff = {
        "mode": "designer",
        "fields": [
            {"field_key": f["field_key"], "db_field": f["db_mapping_field"], "value": enriched.get(f["field_key"])}
            for f in fields
        ],
    }

    if block_invalid and not validation.get("valid", False):
        errors = validation.get("errors") or []
        first_error = errors[0].get("message") if errors else "请检查必填项和字段格式"
        raise FormFillError(t("form_fill.submission_validation_failed", error=first_error), 400)
    return prepared_data, validation, diff


def _normalize_submission_data(schema: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    fields = _schema_fields(schema)
    known_names = {str(field.get("field_name")) for field in fields if field.get("field_name")}
    normalized: dict[str, Any] = {}
    for field in fields:
        name = str(field.get("field_name") or "")
        if not name or name not in data:
            continue
        value = data.get(name)
        normalized[name] = None if value == "" else value
    for key, value in (data or {}).items():
        if key not in known_names:
            normalized[key] = value
    return normalized


def _validate_submission_data(schema: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    fields = _schema_fields(schema)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    fillable_count = 0
    required_count = 0
    filled_count = 0
    known_names: set[str] = set()

    for field in fields:
        name = str(field.get("field_name") or "")
        if not name:
            continue
        known_names.add(name)
        alias = field.get("field_alias") or name
        fillable = _is_fillable_field(field)
        required = bool(field.get("required")) and fillable
        value = data.get(name)
        if fillable:
            fillable_count += 1
        if required:
            required_count += 1
        if not _is_empty(value):
            filled_count += 1

        if required and _is_empty(value):
            errors.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}为必填项",
            })
            continue
        if not _is_empty(value) and not fillable:
            warnings.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}是只读或系统字段，正式回写前需再次确认",
            })
        if not _is_empty(value) and _is_number_field(field) and not _can_parse_number(value):
            errors.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}必须是数字",
            })

    for key in data.keys():
        if key not in known_names:
            warnings.append({
                "field_name": key,
                "field_alias": key,
                "message": f"{key}不在当前表单字段中",
            })

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "field_count": len(fields),
            "fillable_count": fillable_count,
            "required_count": required_count,
            "filled_count": filled_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


def _build_submission_preview(
    schema: dict[str, Any],
    data: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    known_names: set[str] = set()
    for field in _schema_fields(schema):
        name = str(field.get("field_name") or "")
        if not name:
            continue
        known_names.add(name)
        value = data.get(name)
        fields.append({
            "field_name": name,
            "field_alias": field.get("field_alias") or name,
            "db_data_type": field.get("db_data_type"),
            "display_type": field.get("display_type"),
            "required": bool(field.get("required")),
            "editable": bool(field.get("editable")),
            "primary_key": bool(field.get("primary_key")),
            "system_field": bool(field.get("system_field")),
            "submitted": name in data,
            "value": value,
            "status": "empty" if _is_empty(value) else ("editable" if _is_fillable_field(field) else "readonly"),
        })
    for key, value in data.items():
        if key not in known_names:
            fields.append({
                "field_name": key,
                "field_alias": key,
                "submitted": True,
                "value": value,
                "status": "unknown",
            })
    summary = dict(validation.get("summary") or {})
    summary["mode"] = "schema_preview"
    summary["submitted_field_count"] = sum(1 for item in fields if item.get("submitted") and not _is_empty(item.get("value")))
    return {
        "mode": "schema_preview",
        "summary": summary,
        "fields": fields,
    }


def _schema_fields(schema: dict[str, Any]) -> list[dict[str, Any]]:
    fields = schema.get("fields") if isinstance(schema, dict) else []
    if not isinstance(fields, list):
        return []
    return [field for field in fields if isinstance(field, dict)]


def _is_fillable_field(field: dict[str, Any]) -> bool:
    return bool(field.get("editable")) and not bool(field.get("system_field"))


def _is_number_field(field: dict[str, Any]) -> bool:
    data_type = str(field.get("db_data_type") or "").lower()
    display_type = str(field.get("display_type") or "").lower()
    return display_type in {"number", "input_number"} or any(token in data_type for token in ("int", "decimal", "numeric", "float", "double", "real"))


def _can_parse_number(value: Any) -> bool:
    try:
        float(value)
        return True
    except Exception:
        return False
