"""填报核心重构 P-A2b: create + onboard a platform 采集表 from a form's business
column definitions.

This is the storage path for 平台采集(collect) / 指定库建表(create) forms — the
filler defines business columns and the platform materialises a real physical
table, then registers it as an ordinary managed TableConfig so the downstream
fill/validate/writeback machinery is byte-identical to the managed-table path.

Reuses proven primitives, no new DDL engine:
  - CREATE TABLE: db_manager build_create_table_sql + create_table_action
    (multi-dialect, identifier-quoted — NOT the raw f-string ai_indicator path).
  - onboard: table_config_actions.create_managed_table (introspects the just-
    created table -> TableConfig + auto_generate_fields + project-resource bind).
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Optional, Sequence

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, TableConfig, UserAccount
from app.services.db_manager_table_ddl import create_table_action
from app.services.table_config_actions import create_managed_table

from ._common import FormFillError

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _is_safe_identifier(name: Optional[str]) -> bool:
    return bool(name) and bool(_IDENT.match(name)) and len(name) <= 64


def _pk_id_type(db_type: str) -> str:
    return {
        "mysql": "BIGINT AUTO_INCREMENT",
        "postgresql": "BIGSERIAL",
        "kingbase": "BIGSERIAL",
        "sqlite": "INTEGER",
    }.get(db_type, "BIGINT")


def _sql_type(db_type: str, business_type: Optional[str], max_length: Optional[int]) -> str:
    bt = (business_type or "string").strip().lower()
    if bt in ("number", "int", "integer"):
        return "INT"
    if bt in ("decimal", "float", "money", "amount"):
        return "DECIMAL(18,4)"
    if bt == "date":
        return "DATE"
    if bt in ("datetime", "time"):
        return "DATETIME" if db_type == "mysql" else "TIMESTAMP"
    if bt in ("bool", "boolean"):
        return "SMALLINT"
    if bt == "text":
        return "TEXT"
    try:
        n = int(max_length) if max_length else 255
    except (TypeError, ValueError):
        n = 255
    return f"VARCHAR({max(1, min(n, 4000))})"


def build_collection_columns(db_type: str, fields: Sequence[dict]) -> list:
    """Map a form's business columns to physical CREATE-TABLE column specs.

    Prepends a synthetic auto-increment ``id`` primary key — collection tables
    need a key for writeback/update. Each spec is a duck-typed object matching
    what build_create_table_sql expects (.name/.type/.is_nullable/.default_value/
    .comment/.is_primary_key). Physical names are de-duplicated; the caller is
    responsible for passing already-ascii-safe column names.
    """
    cols = [SimpleNamespace(name="id", type=_pk_id_type(db_type), is_nullable=False,
                            default_value=None, comment="主键", is_primary_key=True)]
    seen = {"id"}
    for idx, f in enumerate(fields):
        raw = (f.get("name") or "").strip()
        nm = raw if _is_safe_identifier(raw) else f"f{idx + 1}"
        base, k = nm, 1
        while nm in seen:
            nm = f"{base}_{k}"
            k += 1
        seen.add(nm)
        cols.append(SimpleNamespace(
            name=nm,
            type=_sql_type(db_type, f.get("type"), f.get("max_length")),
            is_nullable=not bool(f.get("required")),
            default_value=None,
            comment=(f.get("comment") or f.get("label") or None),
            is_primary_key=False,
        ))
    return cols


def create_collection_table(
    db: Session,
    *,
    datasource: DatasourceConfig,
    user: UserAccount,
    table_name: str,
    table_alias: Optional[str],
    table_comment: Optional[str],
    fields: Sequence[dict],
    project_id: int,
    folder_id: Optional[int],
    origin: str,
) -> TableConfig:
    """CREATE a physical 采集表 for a form, onboard it, and return the TableConfig.

    origin: 'collection' (platform 采集库) or 'created' (admin-chosen DB). Marks the
    TableConfig so the platform knows it owns the table's structure.
    """
    if not _is_safe_identifier(table_name):
        raise FormFillError(t("form_fill.invalid_collection_table_name", name=str(table_name)), 400)
    if not fields:
        raise FormFillError(t("form_fill.collection_needs_columns"), 400)
    if origin not in ("collection", "created"):
        raise FormFillError(t("form_fill.invalid_collection_origin", origin=str(origin)), 400)

    columns = build_collection_columns(datasource.db_type, fields)

    # 1. CREATE the physical table (identifier-quoted, multi-dialect)
    create_table_action(
        db, datasource, user,
        table_name=table_name, columns=columns, comment=table_comment, execute=True,
    )

    # 2. onboard the now-existing table via the canonical managed-table path
    body = SimpleNamespace(
        datasource_id=datasource.id, project_id=project_id, folder_id=folder_id,
        db_name=datasource.database_name, schema_name=datasource.schema_name,
        table_name=table_name, table_alias=table_alias or table_name,
        table_comment=table_comment, primary_key_fields="id", unique_key_fields=None,
        allow_export_current=1, allow_export_all=1, allow_import_writeback=1,
        allow_insert_rows=1, allow_delete_rows=1,
        template_reserved_blank_rows=200, backup_keep_count=3,
        strict_template_version=1, strict_field_order=1,
    )
    out = create_managed_table(body, db, user)  # commits internally

    # 3. mark provenance + carry business labels (口径/说明) into FieldConfig.field_alias
    tc = db.query(TableConfig).filter(TableConfig.id == out.id).first()
    if tc is not None:
        tc.origin = origin
    label_by_name = {c.name: c.comment for c in columns if c.comment}
    for fc in db.query(FieldConfig).filter(
        FieldConfig.table_config_id == out.id,
        FieldConfig.is_deleted == 0,
    ).all():
        label = label_by_name.get(fc.field_name)
        if label and (not fc.field_alias or fc.field_alias == fc.field_name):
            fc.field_alias = label
    db.commit()
    return tc
