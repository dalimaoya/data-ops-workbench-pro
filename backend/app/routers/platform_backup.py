"""Platform data backup & restore endpoints (v3.0)."""

from fastapi import APIRouter, Depends, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.platform_backup_catalog import (
    delete_platform_backup,
    list_platform_backups,
    resolve_backup_download,
    upload_platform_backup,
)
from app.services.platform_backup_create import create_platform_backup
from app.services.platform_backup_restore_flow import restore_platform_backup
from app.utils.auth import require_role
from app.utils.audit import log_operation

router = APIRouter(prefix="/api/platform", tags=["平台备份"])


# ── Schemas ──

class BackupRequest(BaseModel):
    include_logs: bool = False
    include_backups: bool = False
    format: str = "zip"


class RestoreRequest(BaseModel):
    backup_file: str
    mode: str = "overwrite"  # overwrite / merge
    confirm: bool = False


# ── POST /api/platform/backup ──

@router.post("/backup")
def create_backup(
    req: BackupRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin")),
):
    """Create a platform backup ZIP."""
    return create_platform_backup(req, db, current_user)


# ── GET /api/platform/backup/download/{filename} ──

@router.get("/backup/download/{filename}")
def download_backup(
    filename: str,
    current_user = Depends(require_role("admin")),
):
    """Download a backup ZIP file."""
    path, safe_name = resolve_backup_download(filename)
    return FileResponse(
        path,
        media_type="application/zip",
        filename=safe_name,
    )


# ── GET /api/platform/backup/history ──

@router.get("/backup/history")
def backup_history(
    current_user = Depends(require_role("admin")),
):
    """List historical backup files."""
    return list_platform_backups()


# ── DELETE /api/platform/backup/{filename} ──

@router.delete("/backup/{filename}")
def delete_backup(
    filename: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin")),
):
    """Delete a backup file."""
    result = delete_platform_backup(filename)
    log_operation(
        db,
        "平台备份",
        "删除备份",
        "success",
        target_name=filename,
        message=f"删除平台备份 {filename}",
        operator=current_user.username,
    )
    db.commit()
    return result


# ── POST /api/platform/backup/upload ──

@router.post("/backup/upload")
async def upload_backup(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin")),
):
    """Upload a backup ZIP file and parse its manifest."""
    result = await upload_platform_backup(file)
    data = result.get("data", {})
    filename = data.get("filename") or file.filename
    log_operation(
        db,
        "平台备份",
        "上传备份",
        "success",
        target_name=filename,
        message=f"上传平台备份 {filename}，大小 {data.get('file_size_human') or '-'}",
        operator=current_user.username,
    )
    db.commit()
    return result


# ── POST /api/platform/restore ──

@router.post("/restore")
def restore_backup(
    req: RestoreRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin")),
):
    """Restore platform data from a backup ZIP."""
    try:
        result = restore_platform_backup(req, db)
        data = result.get("data", {}) if isinstance(result, dict) else {}
        try:
            log_operation(
                db,
                "平台备份",
                "导入恢复",
                "success",
                target_name=req.backup_file,
                message=(
                    f"导入恢复平台备份 {req.backup_file}，模式 {req.mode}，"
                    f"恢复前自动备份 {data.get('pre_restore_backup') or '-'}"
                ),
                operator=current_user.username,
            )
            db.commit()
        except Exception:
            db.rollback()
        return result
    except Exception as exc:
        try:
            log_operation(
                db,
                "平台备份",
                "导入恢复",
                "failed",
                target_name=req.backup_file,
                message=f"导入恢复平台备份 {req.backup_file} 失败：{str(exc)}",
                operator=current_user.username,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise
