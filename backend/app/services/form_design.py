"""P1 form-design service: define / activate versioned field designs for a form.

A form starts in legacy "schema" mode (form_schema_json). Creating and
activating a design version flips it to "designer" mode (project_form
.current_version_id + design_mode='designer'), at which point the submission
path validates via the field-rule engine (see form_fill integration).

8.5 decision: every field maps a physical column (db_mapping_field), and when
the managed table has known columns the mapping must be one of them.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import FormDesignVersion, FormFieldDef, FormFieldValidation, ProjectForm, UserAccount
from app.services.form_fill import (
    FormFillError,
    _ensure_form_action,
    _json_dumps,
    _json_loads,
    _username,
    build_form_schema_from_table,
    get_project_form,
)
from app.services.form_validation import fields_from_defs, rules_from_validations
from app.i18n import t

VALID_RULE_TYPES = {"required", "unique", "enum", "range", "format", "cross_field"}


def _known_columns(db: Session, table_config_id: int) -> set[str]:
    schema = build_form_schema_from_table(db, table_config_id)
    return {f.get("field_name") for f in schema.get("fields", []) if f.get("field_name")}


def create_design_version(
    db: Session,
    *,
    user: UserAccount,
    form_id: int,
    fields: list[dict[str, Any]],
    validations: Optional[list[dict[str, Any]]] = None,
    design: Optional[dict[str, Any]] = None,
) -> FormDesignVersion:
    """Create a draft design version with its field defs + validation rules."""
    form = get_project_form(db, user=user, form_id=form_id)
    _ensure_form_action(db, user, form, "manage_form")

    if not fields:
        raise FormFillError(t("form_design.at_least_one_field_required"))

    keys = [(f.get("field_key") or "").strip() for f in fields]
    if any(not k for k in keys):
        raise FormFillError(t("form_design.field_key_empty"))
    if len(set(keys)) != len(keys):
        raise FormFillError(t("form_design.field_key_must_be_unique"))

    known_cols = _known_columns(db, form.table_config_id)
    for field in fields:
        mapping = (field.get("db_mapping_field") or "").strip()
        if not mapping:
            raise FormFillError(t("form_design.field_must_map_physical_column", field_key=field.get('field_key')))
        if known_cols and mapping not in known_cols:
            raise FormFillError(t("form_design.mapped_column_not_in_managed_table", field_key=field.get('field_key'), mapping=mapping))

    for rule in validations or []:
        if rule.get("rule_type") not in VALID_RULE_TYPES:
            raise FormFillError(t("form_design.invalid_validation_rule_type", rule_type=rule.get('rule_type')))

    last = (
        db.query(FormDesignVersion)
        .filter(FormDesignVersion.form_id == form.id)
        .order_by(FormDesignVersion.version_no.desc())
        .first()
    )
    next_no = (last.version_no + 1) if last else 1

    operator = _username(user)
    version = FormDesignVersion(
        project_id=form.project_id, form_id=form.id, version_no=next_no, status="draft",
        design_json=_json_dumps(design or {}), created_by=operator, updated_by=operator,
    )
    db.add(version)
    db.flush()

    key_to_def: dict[str, FormFieldDef] = {}
    for idx, field in enumerate(fields):
        field_def = FormFieldDef(
            project_id=form.project_id, version_id=version.id,
            field_key=field["field_key"].strip(),
            label=(field.get("label") or field["field_key"]).strip(),
            field_type=field.get("field_type") or "string",
            db_mapping_field=field["db_mapping_field"].strip(),
            default_value=field.get("default_value"),
            default_reuse_last=1 if field.get("default_reuse_last") else 0,
            enum_values_json=_json_dumps(field["enum_values"]) if field.get("enum_values") else None,
            display_order=field.get("display_order", idx),
            is_required=1 if field.get("is_required") else 0,
            is_readonly=1 if field.get("is_readonly") else 0,
            is_visible=0 if field.get("is_visible") is False else 1,
            remark=(field.get("remark") or None),
            created_by=operator, updated_by=operator,
        )
        db.add(field_def)
        db.flush()
        key_to_def[field_def.field_key] = field_def

    for rule in validations or []:
        field_key = rule.get("field_key")
        field_def = key_to_def.get(field_key) if field_key else None
        if field_key and field_def is None:
            raise FormFillError(t("form_design.validation_references_unknown_field", field_key=field_key))
        db.add(FormFieldValidation(
            project_id=form.project_id, version_id=version.id,
            field_def_id=field_def.id if field_def else None,
            rule_type=rule["rule_type"],
            rule_config_json=_json_dumps(rule.get("config") or {}),
            error_message=rule.get("error_message"),
            severity=rule.get("severity") or "error",
            sort_no=rule.get("sort_no", 0),
            created_by=operator, updated_by=operator,
        ))

    return version


def activate_design_version(db: Session, *, user: UserAccount, version_id: int) -> FormDesignVersion:
    """Activate a version: archive the prior active one, flip the form to designer mode."""
    version = (
        db.query(FormDesignVersion)
        .filter(FormDesignVersion.id == version_id, FormDesignVersion.is_deleted == 0)
        .first()
    )
    if version is None:
        raise FormFillError(t("form_design.design_version_not_found"), 404)
    form = get_project_form(db, user=user, form_id=version.form_id)
    _ensure_form_action(db, user, form, "manage_form")

    db.query(FormDesignVersion).filter(
        FormDesignVersion.form_id == form.id,
        FormDesignVersion.status == "active",
        FormDesignVersion.id != version.id,
    ).update({"status": "archived"})

    version.status = "active"
    form.current_version_id = version.id
    form.design_mode = "designer"
    db.flush()
    return version


def _design_detail(db: Session, form: ProjectForm, version: FormDesignVersion) -> dict[str, Any]:
    defs = (
        db.query(FormFieldDef)
        .filter(FormFieldDef.version_id == version.id, FormFieldDef.is_deleted == 0)
        .order_by(FormFieldDef.display_order)
        .all()
    )
    vals = (
        db.query(FormFieldValidation)
        .filter(FormFieldValidation.version_id == version.id, FormFieldValidation.is_deleted == 0)
        .all()
    )
    def_by_id = {d.id: d for d in defs}
    return {
        "form_id": form.id,
        "design_mode": form.design_mode,
        "version": {"id": version.id, "version_no": version.version_no, "status": version.status},
        "design": _json_loads(version.design_json, {}),
        "fields": [
            {
                "field_key": d.field_key, "label": d.label, "field_type": d.field_type,
                "db_mapping_field": d.db_mapping_field, "default_value": d.default_value,
                "default_reuse_last": bool(d.default_reuse_last),
                "enum_values": _json_loads(d.enum_values_json, []),
                "display_order": d.display_order, "is_required": bool(d.is_required),
                "is_readonly": bool(d.is_readonly), "is_visible": bool(d.is_visible),
                "remark": d.remark,
            }
            for d in defs
        ],
        "validations": [
            {
                "field_key": def_by_id[v.field_def_id].field_key if v.field_def_id in def_by_id else None,
                "rule_type": v.rule_type, "config": _json_loads(v.rule_config_json, {}),
                "error_message": v.error_message, "severity": v.severity,
            }
            for v in vals
        ],
    }


def get_active_design(db: Session, *, user: UserAccount, form_id: int) -> dict[str, Any]:
    form = get_project_form(db, user=user, form_id=form_id)
    available_columns = sorted(_known_columns(db, form.table_config_id))
    version = (
        db.query(FormDesignVersion).filter(FormDesignVersion.id == form.current_version_id).first()
        if form.current_version_id else None
    )
    if version is None:
        detail = {"form_id": form.id, "design_mode": form.design_mode, "version": None, "design": {}, "fields": [], "validations": []}
    else:
        detail = _design_detail(db, form, version)
    detail["available_columns"] = available_columns
    return detail


def load_active_field_rules(db: Session, form: ProjectForm):
    """Return (engine_fields, engine_rules) for the form's active designer version, else (None, None)."""
    if not form.current_version_id:
        return None, None
    defs = (
        db.query(FormFieldDef)
        .filter(FormFieldDef.version_id == form.current_version_id, FormFieldDef.is_deleted == 0)
        .order_by(FormFieldDef.display_order)
        .all()
    )
    if not defs:
        return None, None
    vals = (
        db.query(FormFieldValidation)
        .filter(FormFieldValidation.version_id == form.current_version_id, FormFieldValidation.is_deleted == 0)
        .all()
    )
    def_by_id = {d.id: d for d in defs}
    return fields_from_defs(defs), rules_from_validations(vals, def_by_id)
