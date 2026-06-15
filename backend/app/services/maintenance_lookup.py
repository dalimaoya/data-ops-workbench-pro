"""Common lookup helpers for data maintenance operations."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, TableConfig
from app.services.project_context import infer_project_id_from_table
from app.services.project_permissions import has_resource_permission, is_admin_scope
from app.utils.permissions import get_permitted_datasource_ids


class MaintenanceLookupError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def ensure_table_config_permission(db: Session, table_config: TableConfig, user=None, action: str = "view") -> None:
    if user is not None:
        permitted_ids = get_permitted_datasource_ids(db, user)
        if permitted_ids is not None and table_config.datasource_id not in permitted_ids:
            raise MaintenanceLookupError(t("data_maintenance.table_not_found"), status_code=403)
        if not is_admin_scope(user):
            project_id = table_config.project_id or infer_project_id_from_table(db, table_config.id)
            if not has_resource_permission(
                db,
                user=user,
                project_id=project_id,
                resource_type="table_config",
                resource_id=table_config.id,
                action=action,
            ):
                raise MaintenanceLookupError(t("data_maintenance.table_not_found"), status_code=403)


def get_table_config(db: Session, table_config_id: int, user=None, action: str = "view") -> TableConfig:
    table_config = db.query(TableConfig).filter(
        TableConfig.id == table_config_id,
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    ).first()
    if not table_config:
        raise MaintenanceLookupError(t("data_maintenance.table_not_found"), status_code=404)
    ensure_table_config_permission(db, table_config, user, action=action)
    return table_config


def get_datasource(db: Session, datasource_id: int) -> DatasourceConfig:
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == datasource_id,
        DatasourceConfig.is_deleted == 0,
    ).first()
    if not datasource:
        raise MaintenanceLookupError(t("data_maintenance.datasource_not_found"), status_code=404)
    return datasource


def get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return (
        db.query(FieldConfig)
        .filter(FieldConfig.table_config_id == table_config_id, FieldConfig.is_deleted == 0)
        .order_by(FieldConfig.field_order_no)
        .all()
    )


def get_table_context(db: Session, table_config_id: int, user=None) -> tuple[TableConfig, DatasourceConfig, list[FieldConfig]]:
    table_config = get_table_config(db, table_config_id, user)
    datasource = get_datasource(db, table_config.datasource_id)
    fields = get_fields(db, table_config.id)
    return table_config, datasource, fields
