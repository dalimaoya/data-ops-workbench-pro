"""File and manifest helpers for platform backup/restore."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from datetime import datetime, timedelta, timezone

from app.database import DATA_DIR

_BJT = timezone(timedelta(hours=8))

BACKUP_DIR = os.path.join(DATA_DIR, "platform_backups")
UPLOAD_DIR = os.path.join(DATA_DIR, "platform_uploads")
os.makedirs(BACKUP_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Current app version - keep in sync with main.py
APP_VERSION = "5.4.2"
MANIFEST_SCHEMA_VERSION = "1.0"
# Minimum app versions that can import backups created by this version.
COMPATIBLE_VERSIONS = {"5.4.2", "5.0.0", "3.0.0", "2.6.0", "2.5.0", "2.4.0", "2.3.0", "2.2.0", "2.1.0", "2.0.0", "1.0"}


def now_bjt() -> datetime:
    return datetime.now(_BJT)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def sanitize_password(_: str) -> str:
    """Replace sensitive value with ***."""
    return "***"


def file_size_human(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes}B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f}KB"
    return f"{size_bytes / (1024 * 1024):.1f}MB"


def quick_backup_db(dest_zip: str) -> None:
    """Quick backup of current platform.db into a ZIP."""
    db_path = os.path.join(DATA_DIR, "platform.db")
    if not os.path.isfile(db_path):
        return
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(db_path, "platform.db")
        manifest = {
            "version": MANIFEST_SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "created_at": now_bjt().isoformat(),
            "created_by": "system-auto",
            "contents": {"platform_config": True, "users": True, "settings": True, "logs": False, "backups": False},
            "stats": {},
            "checksums": {"platform.db": sha256_file(db_path)},
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))


def rollback_from_backup(zip_path: str) -> None:
    """Restore platform.db from a pre-restore backup."""
    if not os.path.isfile(zip_path):
        return
    with zipfile.ZipFile(zip_path, "r") as zf:
        if "platform.db" in zf.namelist():
            target = os.path.join(DATA_DIR, "platform.db")
            with zf.open("platform.db") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
