"""Shared helpers for managed table configuration."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, ProjectResourceBinding, TableConfig, UserAccount, _now_bjt
from app.schemas.table_config import TableConfigOut
from app.utils.permissions import get_permitted_datasource_ids


def generate_table_code(db: Session) -> str:
    today = _now_bjt().strftime("%Y%m%d")
    prefix = f"TB_{today}_"
    last = (
        db.query(TableConfig)
        .filter(TableConfig.table_config_code.like(f"{prefix}%"))
        .order_by(TableConfig.id.desc())
        .first()
    )
    seq = 1
    if last:
        try:
            seq = int(last.table_config_code.split("_")[-1]) + 1
        except ValueError:
            pass
    return f"{prefix}{seq:03d}"


def get_table_datasource(db: Session, ds_id: int, user: UserAccount | None = None) -> DatasourceConfig:
    if user is not None:
        permitted_ids = get_permitted_datasource_ids(db, user)
        if permitted_ids is not None and ds_id not in permitted_ids:
            raise HTTPException(403, t("datasource.not_found"))
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == ds_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        raise HTTPException(404, t("datasource.not_found"))
    return ds


def enrich_table_config_out(db: Session, row: TableConfig) -> TableConfigOut:
    out = TableConfigOut.model_validate(row)
    ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == row.datasource_id).first()
    if ds:
        out.datasource_name = ds.datasource_name
        out.db_type = ds.db_type
    out.field_count = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == row.id, FieldConfig.is_deleted == 0
    ).count()
    binding = db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.resource_type == "table_config",
        ProjectResourceBinding.resource_id == row.id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    out.folder_id = binding.folder_id if binding else None
    return out
