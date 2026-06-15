"""High-level platform backup restore orchestration."""

from __future__ import annotations

import json
import os
import shutil
import zipfile

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.services.platform_backup_files import (
    BACKUP_DIR,
    UPLOAD_DIR,
    now_bjt,
    quick_backup_db,
    rollback_from_backup,
    sha256_file,
)
from app.services.platform_backup_restore import restore_merge, restore_overwrite


def _safe_extract_zip(zf: zipfile.ZipFile, extract_dir: str) -> None:
    """Extract a backup archive while rejecting paths outside extract_dir."""
    extract_root = os.path.realpath(extract_dir)
    for info in zf.infolist():
        member_path = os.path.realpath(os.path.join(extract_root, info.filename))
        if member_path != extract_root and not member_path.startswith(extract_root + os.sep):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid backup path: {info.filename}",
            )
    zf.extractall(extract_root)


def restore_platform_backup(req: object, db: Session) -> dict:
    """Restore platform data from a backup ZIP."""
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")

    safe_name = os.path.basename(req.backup_file)
    backup_path = os.path.join(UPLOAD_DIR, safe_name)
    if not os.path.isfile(backup_path):
        backup_path = os.path.join(BACKUP_DIR, safe_name)
    if not os.path.isfile(backup_path):
        raise HTTPException(status_code=404, detail="Backup file not found")

    try:
        with zipfile.ZipFile(backup_path, "r") as zf:
            if "manifest.json" not in zf.namelist():
                raise HTTPException(status_code=400, detail="Invalid backup: no manifest.json")
            manifest = json.loads(zf.read("manifest.json"))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Corrupted ZIP file")

    backup_app_version = manifest.get("app_version", "")

    pre_restore_ts = now_bjt().strftime("%Y%m%d-%H%M%S")
    pre_restore_name = f"data-ops-internal-pre-restore-{pre_restore_ts}.zip"
    pre_restore_path = os.path.join(BACKUP_DIR, pre_restore_name)
    quick_backup_db(pre_restore_path)

    extract_dir = os.path.join(UPLOAD_DIR, f".restore-{pre_restore_ts}")
    try:
        with zipfile.ZipFile(backup_path, "r") as zf:
            _safe_extract_zip(zf, extract_dir)

        checksums = manifest.get("checksums", {})
        for rel_path, expected_hash in checksums.items():
            fp = os.path.join(extract_dir, rel_path)
            if os.path.isfile(fp):
                actual = sha256_file(fp)
                if actual != expected_hash:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Checksum mismatch for {rel_path}",
                    )

        contents = manifest.get("contents", {})
        if req.mode == "overwrite":
            restore_overwrite(db, extract_dir, contents)
        else:
            restore_merge(db, extract_dir, contents)

        return {
            "success": True,
            "data": {
                "message": "Restore completed successfully",
                "pre_restore_backup": pre_restore_name,
                "mode": req.mode,
                "backup_version": backup_app_version,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        try:
            rollback_from_backup(pre_restore_path)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Restore failed: {str(e)}. Auto-rollback executed.")
    finally:
        if os.path.isdir(extract_dir):
            shutil.rmtree(extract_dir, ignore_errors=True)
