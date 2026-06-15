"""Field generation and sync helpers for managed table configuration."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.ai.rules_engine import suggest_semantic_name, is_system_field
from app.models import FieldConfig, _now_bjt
from app.services.project_memory import find_project_memory_match


def merge_remote_fields(db: Session, table_config_id: int, columns: list, pk_fields_str: str, operator_name: str = "system") -> None:
    """Merge remote columns into existing field configs, preserving user customizations."""
    pk_set = set(f.strip() for f in pk_fields_str.split(","))
    system_keywords = {"created_at", "updated_at", "created_by", "updated_by", "is_deleted",
                       "create_time", "update_time", "create_by", "update_by", "gmt_create", "gmt_modified"}

    existing_fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).all()
    existing_map = {f.field_name: f for f in existing_fields}
    remote_field_names = set()

    for col in columns:
        fname = col["field_name"]
        remote_field_names.add(fname)
        is_pk = fname in pk_set or col.get("is_primary_key", False)
        is_sys = fname.lower() in system_keywords

        if fname in existing_map:
            existing = existing_map[fname]
            existing.db_data_type = col["db_data_type"]
            existing.field_order_no = col.get("ordinal_position", 0)
            existing.is_primary_key = 1 if is_pk else 0
            existing.is_system_field = 1 if is_sys else 0
            if col.get("sample_value") is not None:
                existing.sample_value = str(col["sample_value"])
            existing.updated_by = operator_name
            existing.updated_at = _now_bjt()
        else:
            fc = FieldConfig(
                table_config_id=table_config_id,
                field_name=fname,
                field_alias=fname,
                db_data_type=col["db_data_type"],
                field_order_no=col.get("ordinal_position", 0),
                sample_value=str(col["sample_value"]) if col.get("sample_value") is not None else None,
                is_displayed=1,
                is_editable=0 if is_pk or is_sys else 1,
                is_required=1 if is_pk else 0,
                is_primary_key=1 if is_pk else 0,
                is_unique_key=0,
                is_system_field=1 if is_sys else 0,
                include_in_export=0 if (is_sys and not is_pk) else 1,
                include_in_import=0 if is_pk or is_sys else 1,
                created_by=operator_name,
                updated_by=operator_name,
            )
            db.add(fc)

    for fname, existing in existing_map.items():
        if fname not in remote_field_names:
            existing.is_deleted = 1
            existing.updated_at = _now_bjt()


def auto_generate_fields(
    db: Session,
    table_config_id: int,
    columns: list,
    pk_fields_str: str,
    operator_name: str = "system",
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
) -> None:
    """Generate FieldConfig records from remote column info, with local AI alias suggestion."""
    pk_set = set(f.strip() for f in pk_fields_str.split(","))

    for col in columns:
        fname = col["field_name"]
        is_pk = fname in pk_set or col.get("is_primary_key", False)
        is_sys = is_system_field(fname)

        memory_match = None
        if project_id:
            memory_match = find_project_memory_match(
                db,
                project_id=project_id,
                folder_id=folder_id,
                memory_type="field_alias",
                key=fname,
            )
        if memory_match:
            alias = memory_match["value"]
        else:
            col_comment = col.get("column_comment")
            if col_comment and col_comment.strip() and col_comment.strip() != fname:
                alias = col_comment.strip()
            else:
                alias = suggest_semantic_name(fname) or fname

        fc = FieldConfig(
            table_config_id=table_config_id,
            field_name=fname,
            field_alias=alias,
            db_data_type=col["db_data_type"],
            field_order_no=col.get("ordinal_position", 0),
            sample_value=col.get("sample_value"),
            is_displayed=1,
            is_editable=0 if is_pk or is_sys else 1,
            is_required=1 if is_pk else 0,
            is_primary_key=1 if is_pk else 0,
            is_unique_key=0,
            is_system_field=1 if is_sys else 0,
            include_in_export=0 if (is_sys and not is_pk) else 1,
            include_in_import=0 if is_pk or is_sys else 1,
            created_by=operator_name,
            updated_by=operator_name,
        )
        db.add(fc)
