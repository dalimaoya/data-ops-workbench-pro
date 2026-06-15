"""Field config CRUD endpoints."""

from __future__ import annotations
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FieldConfig, TableConfig, UserAccount, _now_bjt
from app.schemas.table_config import FieldConfigOut, FieldConfigUpdate, FieldConfigBatchUpdate
from app.utils.auth import get_current_user, require_role
from app.i18n import t
from app.services.maintenance_lookup import (
    MaintenanceLookupError,
    ensure_table_config_permission,
    get_table_config,
)

router = APIRouter(prefix="/api/field-config", tags=["字段配置"])


def _ensure_field_table_permission(
    db: Session,
    *,
    field: FieldConfig,
    user: UserAccount,
    action: str,
) -> None:
    table_config = db.query(TableConfig).filter(
        TableConfig.id == field.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if not table_config:
        raise HTTPException(404, t("field_config.table_not_found"))
    try:
        ensure_table_config_permission(db, table_config, user, action=action)
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _get_field_with_table_permission(
    db: Session,
    *,
    field_id: int,
    user: UserAccount,
    action: str,
) -> FieldConfig:
    row = db.query(FieldConfig).filter(
        FieldConfig.id == field_id, FieldConfig.is_deleted == 0
    ).first()
    if not row:
        raise HTTPException(404, t("field_config.not_found"))
    _ensure_field_table_permission(db, field=row, user=user, action=action)
    return row


# ── List fields for a table config ──
@router.get("/{table_config_id}", response_model=List[FieldConfigOut])
def list_fields(
    table_config_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        get_table_config(db, table_config_id, user, action="view")
    except MaintenanceLookupError as exc:
        if exc.status_code == 404:
            raise HTTPException(404, t("field_config.table_not_found")) from exc
        raise HTTPException(exc.status_code, str(exc)) from exc
    fields = (
        db.query(FieldConfig)
        .filter(FieldConfig.table_config_id == table_config_id, FieldConfig.is_deleted == 0)
        .order_by(FieldConfig.field_order_no)
        .all()
    )
    return fields


# ── Get single field ──
@router.get("/detail/{field_id}", response_model=FieldConfigOut)
def get_field(
    field_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    row = db.query(FieldConfig).filter(
        FieldConfig.id == field_id, FieldConfig.is_deleted == 0
    ).first()
    if not row:
        raise HTTPException(404, t("field_config.not_found"))
    try:
        get_table_config(db, row.table_config_id, user, action="view")
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return row


# ── Update single field ──
@router.put("/{field_id}", response_model=FieldConfigOut)
def update_field(
    field_id: int,
    body: FieldConfigUpdate,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    row = _get_field_with_table_permission(db, field_id=field_id, user=user, action="edit")
    updates = body.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(row, k, v)
    row.updated_by = user.username
    row.updated_at = _now_bjt()
    db.commit()
    db.refresh(row)
    return row


# ── Batch update fields ──
@router.put("/batch/update")
def batch_update_fields(
    body: FieldConfigBatchUpdate,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    updates = body.updates.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, t("field_config.no_fields_to_update"))
    rows = []
    for fid in body.field_ids:
        row = db.query(FieldConfig).filter(
            FieldConfig.id == fid, FieldConfig.is_deleted == 0
        ).first()
        if row:
            _ensure_field_table_permission(db, field=row, user=user, action="edit")
            rows.append(row)
    for row in rows:
        for k, v in updates.items():
            setattr(row, k, v)
        row.updated_by = user.username
        row.updated_at = _now_bjt()
    db.commit()
    return {"detail": t("field_config.updated_count", count=len(rows))}


# ── Delete field ──
@router.delete("/{field_id}")
def delete_field(
    field_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    row = _get_field_with_table_permission(db, field_id=field_id, user=user, action="edit")
    row.is_deleted = 1
    row.updated_at = _now_bjt()
    db.commit()
    return {"detail": t("field_config.deleted")}
