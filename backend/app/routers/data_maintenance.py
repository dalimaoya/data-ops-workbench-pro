"""Data maintenance router assembly."""

from __future__ import annotations

from fastapi import APIRouter

from app.routers import (
    data_maintenance_catalog,
    data_maintenance_export,
    data_maintenance_import,
    data_maintenance_online,
)

router = APIRouter(prefix="/api/data-maintenance", tags=["数据维护"])
router.include_router(data_maintenance_catalog.router)
router.include_router(data_maintenance_export.router)
router.include_router(data_maintenance_import.router)
router.include_router(data_maintenance_online.router)
