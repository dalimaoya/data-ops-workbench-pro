"""Catalog queries for data-maintenance table lists."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, FieldConfig, TableConfig, UserAccount
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    apply_table_config_resource_permission_filter,
    is_admin_scope,
    resolve_resource_actions,
)
from app.utils.permissions import get_permitted_datasource_ids


@dataclass
class MaintenanceTableList:
    total: int = 0
    items: list[dict] = field(default_factory=list)

    def to_response(self) -> dict:
        return {"total": self.total, "items": self.items}


def list_maintenance_table_catalog(
    db: Session,
    *,
    user: UserAccount,
    keyword: Optional[str],
    project_id: Optional[int],
    datasource_id: Optional[int],
    db_name: Optional[str],
    page: int,
    page_size: int,
) -> MaintenanceTableList:
    query = db.query(TableConfig).filter(
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    )

    permitted_ids = get_permitted_datasource_ids(db, user)
    if permitted_ids is not None:
        if not permitted_ids:
            return MaintenanceTableList()
        query = query.filter(TableConfig.datasource_id.in_(permitted_ids))
    effective_project_id = project_id
    if not is_admin_scope(user):
        effective_project_id = resolve_project_id(db, project_id)
    if datasource_id:
        query = query.filter(TableConfig.datasource_id == datasource_id)
    if effective_project_id:
        query = query.filter(TableConfig.project_id == effective_project_id)
    if db_name:
        query = query.filter(TableConfig.db_name == db_name)
    if keyword:
        query = query.filter(
            (TableConfig.table_name.contains(keyword)) |
            (TableConfig.table_alias.contains(keyword))
        )
    query = _apply_project_folder_view_filter(
        db,
        query,
        user=user,
        project_id=effective_project_id,
    )

    total = query.count()
    rows = (
        query
        .order_by(TableConfig.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return MaintenanceTableList(
        total=total,
        items=[_table_to_item(db, table_config, user) for table_config in rows],
    )


def _table_to_item(db: Session, table_config: TableConfig, user: UserAccount) -> dict:
    datasource = db.query(DatasourceConfig).filter(DatasourceConfig.id == table_config.datasource_id).first()
    field_count = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id,
        FieldConfig.is_deleted == 0,
    ).count()
    actions = _table_effective_actions(db, table_config, user)
    can_edit = "edit" in actions
    return {
        "id": table_config.id,
        "project_id": table_config.project_id,
        "table_config_code": table_config.table_config_code,
        "datasource_id": table_config.datasource_id,
        "datasource_name": datasource.datasource_name if datasource else None,
        "db_type": datasource.db_type if datasource else None,
        "db_name": table_config.db_name,
        "schema_name": table_config.schema_name,
        "table_name": table_config.table_name,
        "table_alias": table_config.table_alias,
        "config_version": table_config.config_version,
        "structure_check_status": table_config.structure_check_status,
        "field_count": field_count,
        "allow_insert_rows": table_config.allow_insert_rows if can_edit else 0,
        "allow_delete_rows": table_config.allow_delete_rows if can_edit else 0,
        "effective_actions": actions,
        "updated_by": table_config.updated_by,
        "updated_at": table_config.updated_at.isoformat() if table_config.updated_at else None,
    }


def _table_effective_actions(db: Session, table_config: TableConfig, user: UserAccount) -> list[str]:
    project_id = table_config.project_id or resolve_project_id(db, None)
    return resolve_resource_actions(
        db,
        user=user,
        project_id=project_id,
        resource_type="table_config",
        resource_id=table_config.id,
    )


def _apply_project_folder_view_filter(db: Session, query, *, user: UserAccount, project_id: Optional[int]):
    return apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=project_id,
        action="view",
    )
