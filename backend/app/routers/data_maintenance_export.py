"""Data maintenance export endpoints."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.maintenance_export_actions import (
    MaintenanceExportActionError,
    create_async_batch_export_action,
    create_async_export_action,
    execute_batch_export_action,
    execute_template_export_action,
    get_export_info_action,
    get_export_task_download_action,
    list_export_tasks_action,
)
from app.services.data_export import get_batch_export_status
from app.services.maintenance_paths import EXPORT_DIR
from app.utils.auth import get_current_user, require_role

router = APIRouter()


class BatchExportRequest(BaseModel):
    table_config_ids: List[int]


@router.post("/{table_config_id}/export")
def export_template(
    table_config_id: int,
    export_type: str = Query("all", regex="^(current|all)$"),
    keyword: Optional[str] = None,
    field_filters: Optional[str] = None,
    unlocked: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """导出含隐藏元信息的 Excel 模板。"""
    try:
        exported = execute_template_export_action(
            db,
            export_dir=EXPORT_DIR,
            table_config_id=table_config_id,
            export_type=export_type,
            keyword=keyword,
            field_filters=field_filters,
            unlocked=unlocked,
            user=user,
        )
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return FileResponse(
        exported.file_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=exported.file_name,
        headers={"X-Export-Batch-No": exported.batch_no},
    )


@router.get("/{table_config_id}/export-info")
def get_export_info(
    table_config_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """获取导出前的预估信息。"""
    try:
        return get_export_info_action(db, table_config_id=table_config_id, user=user)
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{table_config_id}/async-export")
def async_export(
    table_config_id: int,
    export_type: str = Query("all", regex="^(current|all)$"),
    keyword: Optional[str] = None,
    field_filters: Optional[str] = None,
    unlocked: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """Create async export task for large tables."""
    try:
        return create_async_export_action(
            db,
            table_config_id=table_config_id,
            export_dir=EXPORT_DIR,
            export_type=export_type,
            keyword=keyword,
            field_filters=field_filters,
            unlocked=unlocked,
            user=user,
        )
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/export-tasks")
def list_export_tasks(
    project_id: Optional[int] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """List async export tasks."""
    return list_export_tasks_action(db, project_id=project_id, page=page, page_size=page_size, user=user)


@router.get("/export-tasks/{task_id}/download")
def download_export_task(
    task_id: str,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """Download completed async export file."""
    try:
        download = get_export_task_download_action(db, task_id=task_id, user=user)
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return FileResponse(
        download.file_path,
        media_type=download.media_type,
        filename=download.file_name,
    )


@router.post("/async-batch-export")
def async_batch_export(
    body: BatchExportRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """批量导出(异步任务,打包 zip);用 /export-tasks 轮询、/export-tasks/{id}/download 下载。"""
    try:
        return create_async_batch_export_action(
            db,
            table_config_ids=body.table_config_ids,
            export_dir=EXPORT_DIR,
            user=user,
        )
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/batch-export")
def batch_export(
    body: BatchExportRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """Export multiple tables and package as zip."""
    try:
        result = execute_batch_export_action(
            db,
            table_config_ids=body.table_config_ids,
            export_dir=EXPORT_DIR,
            user=user,
        )
    except MaintenanceExportActionError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return FileResponse(
        result.zip_path,
        media_type="application/zip",
        filename=result.zip_name,
        headers={
            "X-Batch-Export-Status": get_batch_export_status(result, len(body.table_config_ids)),
            "X-Batch-Export-Success-Count": str(result.exported_count),
            "X-Batch-Export-Error-Count": str(len(result.errors)),
        },
    )
