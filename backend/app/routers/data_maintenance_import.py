"""Data maintenance import, diff, writeback, and report endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.maintenance_approval import get_username as _get_username
from app.services.maintenance_import_tasks import (
    MaintenanceImportTaskError,
    execute_import_task_writeback,
    get_compare_report_download,
    get_diff_report_download,
    get_import_diff_response,
    get_import_task_detail,
    retry_import_validation_task,
)
from app.services.maintenance_import_upload import (
    MaintenanceImportUploadError,
    import_template_upload_action,
)
from app.services.maintenance_paths import EXPORT_DIR, UPLOAD_DIR
from app.utils.auth import get_current_user, require_role

router = APIRouter()


class CompareReportRequest(BaseModel):
    format: str = "excel"
    import_task_id: int


@router.post("/{table_config_id}/import")
async def import_template(
    table_config_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """上传平台模板，解析校验，生成差异数据。不直接写库。"""
    file_name = file.filename or "upload.xlsx"
    content = await file.read()
    try:
        return import_template_upload_action(
            db,
            table_config_id=table_config_id,
            file_name=file_name,
            content=content,
            upload_dir=UPLOAD_DIR,
            user=user,
        )
    except MaintenanceImportUploadError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/import-tasks/{task_id}/diff")
def get_import_diff(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """返回原值/新值对比数据。"""
    try:
        return get_import_diff_response(db, task_id=task_id, upload_dir=UPLOAD_DIR, user=user)
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/import-tasks/{task_id}/diff-report")
def get_diff_report(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """Generate and download a diff comparison Excel report."""
    try:
        report = get_diff_report_download(
            db,
            task_id=task_id,
            upload_dir=UPLOAD_DIR,
            export_dir=EXPORT_DIR,
            user=user,
        )
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return FileResponse(
        report.file_path,
        media_type=report.media_type,
        filename=report.file_name,
    )


@router.post("/import-tasks/{task_id}/retry")
def retry_import_validation(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """Retry validation using the original uploaded file."""
    try:
        return retry_import_validation_task(
            db,
            task_id=task_id,
            upload_dir=UPLOAD_DIR,
            operator_user=_get_username(user),
            user=user,
        )
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/import-tasks/{task_id}")
def get_import_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """获取导入任务详情。"""
    try:
        return get_import_task_detail(db, task_id, user=user)
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/import-tasks/{task_id}/writeback")
def writeback(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """执行回写：写前全表备份，写库后记录逐字段变更日志。"""
    try:
        return execute_import_task_writeback(
            db,
            task_id=task_id,
            upload_dir=UPLOAD_DIR,
            user=user,
        )
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{table_config_id}/compare-report")
def generate_compare_report(
    table_config_id: int,
    body: CompareReportRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """Generate a standalone comparison report file (Excel or PDF)."""
    try:
        report = get_compare_report_download(
            db,
            table_config_id=table_config_id,
            import_task_id=body.import_task_id,
            upload_dir=UPLOAD_DIR,
            export_dir=EXPORT_DIR,
            report_format=body.format,
            operator_user=_get_username(user),
            user=user,
        )
    except MaintenanceImportTaskError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return FileResponse(
        report.file_path,
        media_type=report.media_type,
        filename=report.file_name,
    )
