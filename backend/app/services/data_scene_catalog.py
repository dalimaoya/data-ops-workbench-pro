"""List and detail serializers for data scene snapshots."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    DataSceneApplyJob,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    TableConfig,
    UserAccount,
)
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    PROJECT_PERMISSION_ACTIONS,
    apply_related_table_resource_permission_filter,
    has_resource_permission,
    is_admin_scope,
    resolve_resource_actions,
)
from app.i18n import t


class DataSceneCatalogError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def list_data_scenes(
    db: Session,
    *,
    project_id: Optional[int],
    datasource_id: Optional[int],
    status: Optional[str],
    keyword: Optional[str],
    page: int,
    page_size: int,
    user: UserAccount | None = None,
) -> dict:
    query = db.query(DataSceneSnapshot)
    effective_project_id = project_id
    if user is not None and not is_admin_scope(user):
        effective_project_id = resolve_project_id(db, project_id)
    if effective_project_id:
        query = query.filter(DataSceneSnapshot.project_id == effective_project_id)
    if datasource_id:
        query = query.filter(DataSceneSnapshot.datasource_id == datasource_id)
    if status:
        query = query.filter(DataSceneSnapshot.status == status)
    if keyword:
        query = query.filter(
            (DataSceneSnapshot.scene_name.contains(keyword))
            | (DataSceneSnapshot.scene_no.contains(keyword))
        )
    query = _apply_scene_view_filter(
        db,
        query,
        user=user,
        project_id=effective_project_id,
    )

    total = query.count()
    rows = query.order_by(DataSceneSnapshot.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "items": [_scene_list_item(db, row, user=user) for row in rows]}


def get_data_scene_detail(db: Session, scene_id: int, user: UserAccount | None = None) -> dict:
    scene = db.query(DataSceneSnapshot).filter(DataSceneSnapshot.id == scene_id).first()
    if not scene:
        raise DataSceneCatalogError(t("data_scene.scene_version_not_exist"), status_code=404)

    datasource = db.query(DatasourceConfig).filter(DatasourceConfig.id == scene.datasource_id).first()
    rows = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene.id
    ).order_by(DataSceneSnapshotItem.id.asc()).all()
    if user is not None and not is_admin_scope(user):
        rows = [row for row in rows if has_resource_permission(
            db,
            user=user,
            project_id=scene.project_id or 1,
            resource_type="table_config",
            resource_id=row.table_config_id,
            action="view",
        )]
        if not rows:
            raise DataSceneCatalogError(t("data_scene.no_permission_view_scene_version"), status_code=403)
    jobs = db.query(DataSceneApplyJob).filter(
        DataSceneApplyJob.scene_id == scene.id
    ).order_by(DataSceneApplyJob.id.desc()).limit(10).all()

    all_items = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene.id
    ).order_by(DataSceneSnapshotItem.id.asc()).all()
    return {
        "id": scene.id,
        "project_id": scene.project_id,
        "scene_no": scene.scene_no,
        "scene_name": scene.scene_name,
        "datasource_id": scene.datasource_id,
        "datasource_name": datasource.datasource_name if datasource else None,
        "scope_type": scene.scope_type,
        "status": scene.status,
        "baseline_date": scene.baseline_date,
        "table_count": len(rows) if user is not None and not is_admin_scope(user) else scene.table_count,
        "total_row_count": (
            sum(row.record_count or 0 for row in rows)
            if user is not None and not is_admin_scope(user)
            else scene.total_row_count
        ),
        "snapshot_started_at": scene.snapshot_started_at.isoformat() if scene.snapshot_started_at else None,
        "snapshot_finished_at": scene.snapshot_finished_at.isoformat() if scene.snapshot_finished_at else None,
        "operator_user": scene.operator_user,
        "remark": scene.remark,
        "error_message": scene.error_message,
        "created_at": scene.created_at.isoformat() if scene.created_at else None,
        "updated_at": scene.updated_at.isoformat() if scene.updated_at else None,
        "effective_actions": _scene_effective_actions(db, scene, all_items, user),
        "items": [_scene_detail_item(db, row, user=user, project_id=scene.project_id or 1) for row in rows],
        "jobs": [_scene_job_item(job) for job in jobs],
    }


def _scene_list_item(db: Session, scene: DataSceneSnapshot, user: UserAccount | None = None) -> dict:
    datasource = db.query(DatasourceConfig).filter(DatasourceConfig.id == scene.datasource_id).first()
    visible_items = None
    if user is not None and not is_admin_scope(user):
        visible_items = [
            item
            for item in db.query(DataSceneSnapshotItem).filter(DataSceneSnapshotItem.scene_id == scene.id).all()
            if has_resource_permission(
                db,
                user=user,
                project_id=scene.project_id or 1,
                resource_type="table_config",
                resource_id=item.table_config_id,
                action="view",
            )
        ]
    all_items = db.query(DataSceneSnapshotItem).filter(DataSceneSnapshotItem.scene_id == scene.id).all()
    return {
        "id": scene.id,
        "project_id": scene.project_id,
        "scene_no": scene.scene_no,
        "scene_name": scene.scene_name,
        "datasource_id": scene.datasource_id,
        "datasource_name": datasource.datasource_name if datasource else None,
        "scope_type": scene.scope_type,
        "status": scene.status,
        "baseline_date": scene.baseline_date,
        "table_count": len(visible_items) if visible_items is not None else scene.table_count,
        "total_row_count": (
            sum(item.record_count or 0 for item in visible_items)
            if visible_items is not None
            else scene.total_row_count
        ),
        "snapshot_started_at": scene.snapshot_started_at.isoformat() if scene.snapshot_started_at else None,
        "snapshot_finished_at": scene.snapshot_finished_at.isoformat() if scene.snapshot_finished_at else None,
        "operator_user": scene.operator_user,
        "remark": scene.remark,
        "error_message": scene.error_message,
        "created_at": scene.created_at.isoformat() if scene.created_at else None,
        "updated_at": scene.updated_at.isoformat() if scene.updated_at else None,
        "effective_actions": _scene_effective_actions(db, scene, all_items, user),
    }


def _scene_detail_item(
    db: Session,
    item: DataSceneSnapshotItem,
    *,
    user: UserAccount | None,
    project_id: int,
) -> dict:
    table_config = db.query(TableConfig).filter(TableConfig.id == item.table_config_id).first()
    return {
        "id": item.id,
        "scene_id": item.scene_id,
        "table_config_id": item.table_config_id,
        "table_name": item.source_table_name,
        "table_alias": table_config.table_alias if table_config else None,
        "snapshot_table_name": item.snapshot_table_name,
        "scene_table_name": item.scene_table_name,
        "record_count": item.record_count,
        "structure_hash": item.structure_hash,
        "current_structure_hash": table_config.structure_version_hash if table_config else None,
        "copy_status": item.copy_status,
        "error_message": item.error_message,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "effective_actions": resolve_resource_actions(
            db,
            user=user,
            project_id=project_id,
            resource_type="table_config",
            resource_id=item.table_config_id,
        ) if user is not None else [],
    }


def _scene_effective_actions(
    db: Session,
    scene: DataSceneSnapshot,
    items: list[DataSceneSnapshotItem],
    user: UserAccount | None,
) -> list[str]:
    if user is None or not items:
        return []
    project_id = scene.project_id or 1
    actions: list[str] = []
    for action in PROJECT_PERMISSION_ACTIONS:
        if all(
            has_resource_permission(
                db,
                user=user,
                project_id=project_id,
                resource_type="table_config",
                resource_id=item.table_config_id,
                action=action,
            )
            for item in items
        ):
            actions.append(action)
    return actions


def _scene_job_item(job: DataSceneApplyJob) -> dict:
    return {
        "id": job.id,
        "apply_batch_no": job.apply_batch_no,
        "apply_type": job.apply_type,
        "source_type": job.source_type,
        "status": job.status,
        "table_count": job.table_count,
        "total_row_count": job.total_row_count,
        "operator_user": job.operator_user,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "error_detail_json": job.error_detail_json,
    }


def _apply_scene_view_filter(db: Session, query, *, user: UserAccount | None, project_id: Optional[int]):
    if user is None or is_admin_scope(user) or not project_id:
        return query
    item_query = db.query(DataSceneSnapshotItem.scene_id)
    item_query = apply_related_table_resource_permission_filter(
        db,
        item_query,
        table_id_column=DataSceneSnapshotItem.table_config_id,
        user=user,
        project_id=project_id,
        action="view",
    )
    item_query = item_query.distinct()
    return query.filter(DataSceneSnapshot.id.in_(item_query))
