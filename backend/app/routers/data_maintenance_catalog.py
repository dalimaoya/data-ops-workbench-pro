"""Data maintenance table catalog and read endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.maintenance_catalog import list_maintenance_table_catalog
from app.services.maintenance_read_actions import (
    MaintenanceReadActionError,
    browse_table_data_action,
    get_max_primary_key_action,
)
from app.utils.auth import get_current_user

router = APIRouter()


@router.get("/tables")
def list_maintenance_tables(
    keyword: Optional[str] = None,
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    db_name: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """可维护表列表，支持按数据源、数据库和关键词筛选。"""
    return list_maintenance_table_catalog(
        db,
        user=user,
        keyword=keyword,
        project_id=project_id,
        datasource_id=datasource_id,
        db_name=db_name,
        page=page,
        page_size=page_size,
    ).to_response()


@router.get("/{table_config_id}/max-pk")
def get_max_pk(
    table_config_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return get_max_primary_key_action(db, table_config_id=table_config_id, user=user)
    except MaintenanceReadActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/{table_config_id}/data")
def browse_table_data(
    table_config_id: int,
    keyword: Optional[str] = None,
    field_filters: Optional[str] = None,
    structured_filters: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """分页读取业务表数据，所有字段值按文本返回。"""
    try:
        return browse_table_data_action(
            db,
            table_config_id=table_config_id,
            keyword=keyword,
            field_filters=field_filters,
            structured_filters=structured_filters,
            page=page,
            page_size=page_size,
            user=user,
        )
    except MaintenanceReadActionError as exc:
        raise HTTPException(exc.status_code, str(exc))
