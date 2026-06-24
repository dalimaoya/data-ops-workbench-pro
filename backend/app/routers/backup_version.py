"""Backup version management: list, detail, rollback."""

from __future__ import annotations
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import false
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    TableBackupVersion, TableConfig, DatasourceConfig, WritebackLog,
    SystemOperationLog,
)
from app.utils.auth import require_role
from app.models import UserAccount
from app.i18n import t
from app.services.backup_rollback import (
    BackupRollbackError,
    execute_backup_rollback,
    preview_backup_rollback,
)
from app.services.maintenance_lookup import MaintenanceLookupError, get_table_config
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    apply_related_table_resource_permission_filter,
    is_admin_scope,
    resolve_resource_actions,
)
from app.utils.permissions import get_permitted_datasource_ids

router = APIRouter(prefix="/api/backup-versions", tags=["版本回退"])


def _log_operation(db: Session, module: str, op_type: str, target_id: Optional[int],
                   target_name: Optional[str], status: str, message: Optional[str] = None,
                   operator: str = "admin", project_id: Optional[int] = None):
    log = SystemOperationLog(
        project_id=project_id or 1,
        operation_type=op_type,
        operation_module=module,
        target_id=target_id,
        target_name=target_name,
        operation_status=status,
        operation_message=message,
        operator_user=operator,
    )
    db.add(log)


@router.get("")
def list_backup_versions(
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    table_name: Optional[str] = None,
    backup_version_no: Optional[str] = None,
    operator_user: Optional[str] = None,
    trigger_type: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """备份版本列表（支持按数据源/表名/版本号/来源/时间范围/操作人筛选）。"""
    q = db.query(TableBackupVersion)

    effective_project_id = project_id
    if not is_admin_scope(user):
        effective_project_id = resolve_project_id(db, project_id)
    if effective_project_id:
        q = q.filter(TableBackupVersion.project_id == effective_project_id)
    if datasource_id:
        q = q.filter(TableBackupVersion.datasource_id == datasource_id)
    if table_name:
        q = q.filter(TableBackupVersion.source_table_name.contains(table_name))
    if backup_version_no:
        q = q.filter(TableBackupVersion.backup_version_no.contains(backup_version_no))
    if operator_user:
        q = q.filter(TableBackupVersion.operator_user.contains(operator_user))
    if trigger_type:
        q = q.filter(TableBackupVersion.trigger_type == trigger_type)
    if start_time:
        try:
            st = datetime.fromisoformat(start_time)
            q = q.filter(TableBackupVersion.created_at >= st)
        except ValueError:
            pass
    if end_time:
        try:
            et = datetime.fromisoformat(end_time)
            q = q.filter(TableBackupVersion.created_at <= et)
        except ValueError:
            pass
    q = _apply_backup_version_permission_filter(
        db,
        q,
        user=user,
        project_id=effective_project_id,
        action="view",
    )

    total = q.count()
    rows = q.order_by(TableBackupVersion.id.desc()).offset((page - 1) * page_size).limit(page_size).all()

    items = []
    for r in rows:
        ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == r.datasource_id).first()
        tc = db.query(TableConfig).filter(TableConfig.id == r.table_config_id).first()
        items.append({
            "id": r.id,
            "project_id": r.project_id,
            "backup_version_no": r.backup_version_no,
            "datasource_id": r.datasource_id,
            "datasource_name": ds.datasource_name if ds else None,
            "table_config_id": r.table_config_id,
            "table_name": r.source_table_name,
            "table_alias": tc.table_alias if tc else None,
            "backup_table_name": r.backup_table_name,
            "backup_time": r.created_at.isoformat() if r.created_at else None,
            "trigger_type": r.trigger_type,
            "related_writeback_batch_no": r.related_writeback_batch_no,
            "record_count": r.record_count,
            "storage_status": r.storage_status,
            "can_rollback": r.can_rollback,
            "effective_actions": resolve_resource_actions(
                db,
                user=user,
                project_id=r.project_id or tc.project_id if tc else r.project_id or 1,
                resource_type="table_config",
                resource_id=r.table_config_id,
            ),
            "operator_user": r.operator_user,
        })

    return {"total": total, "items": items}


@router.get("/{version_id}")
def get_backup_version_detail(version_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin", "operator"))):
    """备份版本详情。"""
    r = db.query(TableBackupVersion).filter(TableBackupVersion.id == version_id).first()
    if not r:
        raise HTTPException(404, t("backup.not_found"))
    _ensure_backup_version_permission(db, r, user, action="view")

    ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == r.datasource_id).first()
    tc = db.query(TableConfig).filter(TableConfig.id == r.table_config_id).first()

    # Try to find related writeback log
    wb = None
    if r.related_writeback_batch_no:
        wb = db.query(WritebackLog).filter(
            WritebackLog.writeback_batch_no == r.related_writeback_batch_no
        ).first()

    return {
        "id": r.id,
        "backup_version_no": r.backup_version_no,
        "datasource_id": r.datasource_id,
        "datasource_name": ds.datasource_name if ds else None,
        "db_type": ds.db_type if ds else None,
        "table_config_id": r.table_config_id,
        "table_name": r.source_table_name,
        "table_alias": tc.table_alias if tc else None,
        "source_db_name": r.source_db_name,
        "source_schema_name": r.source_schema_name,
        "backup_table_name": r.backup_table_name,
        "trigger_type": r.trigger_type,
        "related_writeback_batch_no": r.related_writeback_batch_no,
        "record_count": r.record_count,
        "storage_status": r.storage_status,
        "can_rollback": r.can_rollback,
        "effective_actions": resolve_resource_actions(
            db,
            user=user,
            project_id=r.project_id or tc.project_id if tc else r.project_id or 1,
            resource_type="table_config",
            resource_id=r.table_config_id,
        ),
        "backup_started_at": r.backup_started_at.isoformat() if r.backup_started_at else None,
        "backup_finished_at": r.backup_finished_at.isoformat() if r.backup_finished_at else None,
        "operator_user": r.operator_user,
        "remark": r.remark,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "writeback_info": {
            "writeback_batch_no": wb.writeback_batch_no,
            "total_row_count": wb.total_row_count,
            "success_row_count": wb.success_row_count,
            "failed_row_count": wb.failed_row_count,
            "writeback_status": wb.writeback_status,
            "started_at": wb.started_at.isoformat() if wb and wb.started_at else None,
            "finished_at": wb.finished_at.isoformat() if wb and wb.finished_at else None,
        } if wb else None,
    }


@router.get("/{version_id}/preview")
def preview_rollback_version(version_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin", "operator"))):
    """预演回退影响范围：读取当前表和备份表行数，不修改真实数据。"""
    bv = db.query(TableBackupVersion).filter(TableBackupVersion.id == version_id).first()
    if not bv:
        raise HTTPException(404, t("backup.not_found"))
    tc = _ensure_backup_version_permission(db, bv, user, action="view")
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == bv.datasource_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        raise HTTPException(404, t("backup.datasource_not_found"))

    try:
        return preview_backup_rollback(
            backup_version=bv,
            table_config=tc,
            datasource=ds,
        ).to_response()
    except BackupRollbackError as e:
        raise HTTPException(500, str(e))


@router.post("/{version_id}/rollback")
def rollback_version(version_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    """执行回退：先备份当前数据，再从备份表恢复到原表，记录日志。"""
    bv = db.query(TableBackupVersion).filter(TableBackupVersion.id == version_id).first()
    if not bv:
        raise HTTPException(404, t("backup.not_found"))
    if not bv.can_rollback:
        raise HTTPException(400, t("backup.not_rollbackable"))
    if bv.storage_status != "valid":
        raise HTTPException(400, t("backup.status_abnormal", status=bv.storage_status))

    tc = _ensure_backup_version_permission(db, bv, user, action="rollback")
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == bv.datasource_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        raise HTTPException(404, t("backup.datasource_not_found"))

    try:
        result = execute_backup_rollback(
            db,
            backup_version=bv,
            table_config=tc,
            datasource=ds,
            operator_user=user.username,
        )
        return result.to_response()
    except BackupRollbackError as e:
        _log_operation(
            db, "数据维护", "执行回退",
            target_id=tc.id,
            target_name=f"{tc.table_name} -> {bv.backup_version_no}",
            status="failed",
            message=str(e),
            operator=user.username,
            project_id=tc.project_id or bv.project_id,
        )
        db.commit()
        raise HTTPException(500, str(e))


def _ensure_backup_version_permission(
    db: Session,
    backup_version: TableBackupVersion,
    user: UserAccount,
    *,
    action: str,
) -> TableConfig:
    try:
        return get_table_config(db, backup_version.table_config_id, user, action=action)
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _apply_backup_version_permission_filter(
    db: Session,
    query,
    *,
    user: UserAccount,
    project_id: Optional[int],
    action: str,
):
    if is_admin_scope(user):
        return query
    permitted_ids = get_permitted_datasource_ids(db, user)
    if permitted_ids is not None:
        if not permitted_ids:
            return query.filter(false())
        query = query.filter(TableBackupVersion.datasource_id.in_(permitted_ids))
    if not project_id:
        return query
    return apply_related_table_resource_permission_filter(
        db,
        query,
        table_id_column=TableBackupVersion.table_config_id,
        user=user,
        project_id=project_id,
        action=action,
    )
