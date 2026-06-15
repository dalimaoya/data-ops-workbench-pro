"""Listing and lookup services for managed table configuration."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.i18n import t
from app.models import TableConfig, UserAccount
from app.schemas.table_config import SampleDataResponse
from app.services.table_config_common import enrich_table_config_out, get_table_datasource
from app.services.table_config_remote import fetch_table_sample_data
from app.services.project_permissions import apply_table_config_resource_permission_filter
from app.utils.permissions import get_permitted_datasource_ids


def _apply_table_filters(
    query,
    *,
    project_id: int | None,
    datasource_id: int | None,
    db_name: str | None,
    status: str | None,
    keyword: str | None,
):
    if datasource_id:
        query = query.filter(TableConfig.datasource_id == datasource_id)
    if project_id:
        query = query.filter(TableConfig.project_id == project_id)
    if db_name:
        query = query.filter(TableConfig.db_name == db_name)
    if status:
        query = query.filter(TableConfig.status == status)
    if keyword:
        query = query.filter(
            (TableConfig.table_name.contains(keyword)) |
            (TableConfig.table_alias.contains(keyword))
        )
    return query


def build_permitted_table_query(db: Session, user: UserAccount):
    query = db.query(TableConfig).filter(TableConfig.is_deleted == 0)
    permitted_ids = get_permitted_datasource_ids(db, user)
    if permitted_ids is not None:
        if not permitted_ids:
            return None
        query = query.filter(TableConfig.datasource_id.in_(permitted_ids))
    return query


def list_managed_tables(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None,
    datasource_id: int | None,
    db_name: str | None,
    status: str | None,
    keyword: str | None,
    page: int,
    page_size: int,
) -> list:
    query = build_permitted_table_query(db, user)
    if query is None:
        return []
    query = _apply_table_filters(
        query,
        project_id=project_id,
        datasource_id=datasource_id,
        db_name=db_name,
        status=status,
        keyword=keyword,
    )
    query = apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=project_id,
        action="view",
    )
    rows = query.order_by(TableConfig.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return [enrich_table_config_out(db, row) for row in rows]


def count_managed_tables(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None,
    datasource_id: int | None,
    db_name: str | None,
    status: str | None,
    keyword: str | None,
) -> dict:
    query = build_permitted_table_query(db, user)
    if query is None:
        return {"total": 0}
    query = _apply_table_filters(
        query,
        project_id=project_id,
        datasource_id=datasource_id,
        db_name=db_name,
        status=status,
        keyword=keyword,
    )
    query = apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=project_id,
        action="view",
    )
    return {"total": query.count()}


def _get_permitted_table_row(db: Session, user: UserAccount, tc_id: int) -> TableConfig:
    query = build_permitted_table_query(db, user)
    if query is None:
        raise HTTPException(404, t("table_config.not_found"))
    row = query.filter(TableConfig.id == tc_id).first()
    if not row:
        raise HTTPException(404, t("table_config.not_found"))
    query = apply_table_config_resource_permission_filter(
        db,
        db.query(TableConfig).filter(TableConfig.id == tc_id),
        user=user,
        project_id=row.project_id,
        action="view",
    )
    if not query.first():
        raise HTTPException(404, t("table_config.not_found"))
    return row


def get_managed_table(db: Session, user: UserAccount, tc_id: int):
    row = _get_permitted_table_row(db, user, tc_id)
    return enrich_table_config_out(db, row)


def get_managed_table_sample_data(
    db: Session,
    user: UserAccount,
    *,
    tc_id: int,
    limit: int,
) -> SampleDataResponse:
    row = _get_permitted_table_row(db, user, tc_id)
    ds = get_table_datasource(db, row.datasource_id, user)
    return fetch_table_sample_data(ds, row, limit=limit)
