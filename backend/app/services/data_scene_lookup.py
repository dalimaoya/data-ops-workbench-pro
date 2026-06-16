"""Lookup helpers for data scene route orchestration."""

from __future__ import annotations

from typing import List

from sqlalchemy.orm import Session

from app.models import DataSceneSnapshot, DataSceneSnapshotItem, DatasourceConfig, TableConfig, UserAccount
from app.services.project_permissions import has_resource_permission
from app.i18n import t


class DataSceneLookupError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def get_enabled_datasource(db: Session, datasource_id: int) -> DatasourceConfig:
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if not datasource:
        raise DataSceneLookupError(t("data_scene.datasource_not_exist_or_disabled"), status_code=404)
    return datasource


def get_scene_or_error(db: Session, scene_id: int) -> DataSceneSnapshot:
    scene = db.query(DataSceneSnapshot).filter(DataSceneSnapshot.id == scene_id).first()
    if not scene:
        raise DataSceneLookupError(t("data_scene.scene_version_not_exist"), status_code=404)
    return scene


def query_scene_tables_for_scope(
    db: Session,
    *,
    project_id: int | None = None,
    datasource_id: int,
    scope_type: str,
    table_ids: List[int],
) -> List[TableConfig]:
    query = db.query(TableConfig).filter(
        TableConfig.datasource_id == datasource_id,
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    )
    if project_id:
        query = query.filter(TableConfig.project_id == project_id)
    if scope_type == "all_managed":
        return query.order_by(TableConfig.id.asc()).all()
    if scope_type != "selected":
        raise DataSceneLookupError(t("data_scene.scope_must_be_all_managed_or_selected"), status_code=400)
    if not table_ids:
        raise DataSceneLookupError(t("data_scene.select_at_least_one_managed_table"), status_code=400)

    rows = query.filter(TableConfig.id.in_(table_ids)).order_by(TableConfig.id.asc()).all()
    if len(rows) != len(set(table_ids)):
        raise DataSceneLookupError(t("data_scene.managed_table_not_in_datasource_or_disabled"), status_code=400)
    return rows


def get_scene_item_or_error(db: Session, scene_id: int, item_id: int) -> DataSceneSnapshotItem:
    item = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.id == item_id,
        DataSceneSnapshotItem.scene_id == scene_id,
    ).first()
    if not item:
        raise DataSceneLookupError(t("data_scene.scene_table_not_exist"), status_code=404)
    return item


def get_table_config_or_error(db: Session, table_config_id: int) -> TableConfig:
    table_config = db.query(TableConfig).filter(
        TableConfig.id == table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if not table_config:
        raise DataSceneLookupError(t("data_scene.managed_table_config_not_exist"), status_code=404)
    return table_config


def assert_scene_table_action_allowed(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    table_config_id: int,
    action: str,
) -> None:
    if not has_resource_permission(
        db,
        user=user,
        project_id=project_id,
        resource_type="table_config",
        resource_id=table_config_id,
        action=action,
    ):
        raise DataSceneLookupError(t("data_scene.no_permission_operate_scene_table"), status_code=403)


def assert_scene_items_action_allowed(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    items: list[DataSceneSnapshotItem],
    action: str,
) -> None:
    for item in items:
        assert_scene_table_action_allowed(
            db,
            user=user,
            project_id=project_id,
            table_config_id=item.table_config_id,
            action=action,
        )


def list_success_scene_items(db: Session, scene_id: int) -> list[DataSceneSnapshotItem]:
    return db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene_id,
        DataSceneSnapshotItem.copy_status == "success",
    ).order_by(DataSceneSnapshotItem.id.asc()).all()
