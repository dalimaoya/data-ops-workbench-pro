"""Facade for platform backup restore modes."""

from __future__ import annotations

from app.services.platform_backup_restore_merge import restore_merge
from app.services.platform_backup_restore_overwrite import restore_overwrite

__all__ = ["restore_merge", "restore_overwrite"]
