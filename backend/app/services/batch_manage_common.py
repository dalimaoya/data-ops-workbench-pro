"""Shared helpers for batch table management."""

from __future__ import annotations

from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.i18n import t
from app.models import DatasourceConfig, TableConfig, UserAccount, _now_bjt
from app.utils.permissions import get_permitted_datasource_ids


def get_batch_datasource(db: Session, ds_id: int, user: UserAccount | None = None) -> DatasourceConfig:
    if user is not None:
        permitted_ids = get_permitted_datasource_ids(db, user)
        if permitted_ids is not None and ds_id not in permitted_ids:
            raise HTTPException(403, t("batch_manage.datasource_not_found"))
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == ds_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        raise HTTPException(404, t("batch_manage.datasource_not_found"))
    return ds


def generate_table_config_code(db: Session) -> str:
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
