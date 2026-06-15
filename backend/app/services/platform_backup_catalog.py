"""Catalog operations for platform backup archives."""

from __future__ import annotations

import json
import os
import zipfile
from datetime import datetime

from fastapi import HTTPException, UploadFile

from app.services.platform_backup_files import BACKUP_DIR, UPLOAD_DIR, file_size_human


def _is_user_backup_file(filename: str) -> bool:
    """Return True for user-downloadable platform backup archives."""
    return (
        filename.endswith(".zip")
        and filename.startswith("data-ops-backup-")
        and not filename.startswith("data-ops-backup-pre-restore-")
        and not filename.startswith("data-ops-internal-")
    )


def resolve_backup_download(filename: str) -> tuple[str, str]:
    """Return a safe local path and filename for a backup download."""
    safe_name = os.path.basename(filename)
    if not _is_user_backup_file(safe_name):
        raise HTTPException(status_code=404, detail="Backup file not found")
    path = os.path.join(BACKUP_DIR, safe_name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Backup file not found")
    return path, safe_name


def list_platform_backups() -> dict:
    """List historical backup files."""
    items = []
    for fn in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if _is_user_backup_file(fn):
            fp = os.path.join(BACKUP_DIR, fn)
            size = os.path.getsize(fp)
            contents_summary = ""
            try:
                with zipfile.ZipFile(fp, "r") as zf:
                    if "manifest.json" in zf.namelist():
                        manifest = json.loads(zf.read("manifest.json"))
                        parts = []
                        c = manifest.get("contents", {})
                        if c.get("platform_config"):
                            parts.append("config")
                        if c.get("users"):
                            parts.append("users")
                        if c.get("settings"):
                            parts.append("settings")
                        if c.get("project_config"):
                            parts.append("project")
                        if c.get("project_memory"):
                            parts.append("memory")
                        if c.get("logs"):
                            parts.append("logs")
                        if c.get("backups"):
                            parts.append("backups")
                        contents_summary = "+".join(parts)
            except Exception:
                contents_summary = "unknown"

            created_at = ""
            try:
                ts_part = fn.replace("data-ops-backup-", "").replace(".zip", "")
                dt = datetime.strptime(ts_part, "%Y%m%d-%H%M%S")
                created_at = dt.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                created_at = ""

            items.append({
                "filename": fn,
                "file_size": size,
                "file_size_human": file_size_human(size),
                "contents": contents_summary,
                "created_at": created_at,
                "download_url": f"/api/platform/backup/download/{fn}",
            })
    return {"success": True, "data": items}


def delete_platform_backup(filename: str) -> dict:
    """Delete a backup file."""
    safe_name = os.path.basename(filename)
    if not _is_user_backup_file(safe_name):
        raise HTTPException(status_code=404, detail="Backup file not found")
    path = os.path.join(BACKUP_DIR, safe_name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Backup file not found")
    os.remove(path)
    return {"success": True}


async def upload_platform_backup(file: UploadFile) -> dict:
    """Upload a backup ZIP file and parse its manifest."""
    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only ZIP files are accepted")

    safe_name = os.path.basename(file.filename)
    dest = os.path.join(UPLOAD_DIR, safe_name)
    with open(dest, "wb") as f:
        content = await file.read()
        f.write(content)

    try:
        with zipfile.ZipFile(dest, "r") as zf:
            if "manifest.json" not in zf.namelist():
                os.remove(dest)
                raise HTTPException(status_code=400, detail="Invalid backup: manifest.json not found")
            manifest = json.loads(zf.read("manifest.json"))
    except zipfile.BadZipFile:
        os.remove(dest)
        raise HTTPException(status_code=400, detail="Invalid or corrupted ZIP file")

    file_size = os.path.getsize(dest)
    return {
        "success": True,
        "data": {
            "filename": safe_name,
            "file_size": file_size,
            "file_size_human": file_size_human(file_size),
            "manifest": manifest,
        },
    }
