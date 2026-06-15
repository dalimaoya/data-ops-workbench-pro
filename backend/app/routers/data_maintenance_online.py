"""Data maintenance online edit endpoints."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.maintenance_online_actions import (
    MaintenanceOnlineActionError,
    execute_batch_insert_action,
    execute_clear_table_action,
    execute_delete_rows_action,
    execute_inline_insert_action,
    execute_inline_update_action,
)
from app.utils.auth import require_role

router = APIRouter()


class InlineChange(BaseModel):
    pk_values: Dict[str, str]
    updates: Dict[str, Optional[str]]


class InlineUpdateRequest(BaseModel):
    changes: List[InlineChange]


class InlineInsertRequest(BaseModel):
    row_data: Dict[str, Optional[str]]


class DeleteRowsRequest(BaseModel):
    pk_values: List[str]


class BatchInsertRequest(BaseModel):
    rows: List[Dict[str, Optional[str]]]


@router.put("/{table_config_id}/inline-update")
def inline_update(
    table_config_id: int,
    body: InlineUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """行内编辑：写前备份，逐行 UPDATE，记录 writeback_log 和 field_change_log。"""
    changes = [{"pk_values": change.pk_values, "updates": change.updates} for change in body.changes]
    try:
        return execute_inline_update_action(
            db,
            table_config_id=table_config_id,
            changes=changes,
            user=user,
        )
    except MaintenanceOnlineActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{table_config_id}/inline-insert")
def inline_insert(
    table_config_id: int,
    body: InlineInsertRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """单行新增：写前备份，INSERT 后记录日志。"""
    try:
        return execute_inline_insert_action(
            db,
            table_config_id=table_config_id,
            row_data=body.row_data,
            user=user,
        )
    except MaintenanceOnlineActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.delete("/{table_config_id}/rows")
def delete_rows(
    table_config_id: int,
    body: DeleteRowsRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """按主键批量删除数据行（写前备份 + 逐字段变更日志）。"""
    try:
        return execute_delete_rows_action(
            db,
            table_config_id=table_config_id,
            pk_values=body.pk_values,
            user=user,
        )
    except MaintenanceOnlineActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{table_config_id}/batch-insert")
def batch_insert(
    table_config_id: int,
    body: BatchInsertRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """批量新增行：写前备份，逐行 INSERT 后记录日志。"""
    try:
        return execute_batch_insert_action(
            db,
            table_config_id=table_config_id,
            rows=body.rows,
            user=user,
        )
    except MaintenanceOnlineActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.delete("/{table_config_id}/clear")
def clear_table(
    table_config_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """清空表中所有数据（写前备份）。"""
    try:
        return execute_clear_table_action(
            db,
            table_config_id=table_config_id,
            user=user,
        )
    except MaintenanceOnlineActionError as exc:
        raise HTTPException(exc.status_code, str(exc))
