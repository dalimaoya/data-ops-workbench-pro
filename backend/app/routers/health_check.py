"""v3.0-P2: Data source health check — run / history / config."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.health_check_config import (
    get_health_check_config,
    update_health_check_config,
)
from app.services.health_check_history import list_health_check_history
from app.services.health_check_runner import run_datasource_health_check
from app.utils.auth import require_role

router = APIRouter(prefix="/api/health-check", tags=["Health Check"])


class HealthCheckConfigUpdate(BaseModel):
    check_interval_minutes: Optional[int] = None
    auto_check_enabled: Optional[bool] = None
    notify_on_error: Optional[bool] = None
    slow_threshold_ms: Optional[int] = None


@router.post("/run")
def run_health_check(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Execute health check on all enabled data sources."""
    return run_datasource_health_check(db, user)


@router.get("/history")
def health_check_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    datasource_id: Optional[int] = None,
    check_status: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Query health check history."""
    return list_health_check_history(
        db,
        page=page,
        page_size=page_size,
        datasource_id=datasource_id,
        check_status=check_status,
    )


@router.get("/config")
def get_health_config(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Get health check configuration."""
    return get_health_check_config(db, operator_user=user.username)


@router.put("/config")
def update_health_config(
    body: HealthCheckConfigUpdate,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Update health check configuration."""
    return update_health_check_config(db, body=body, operator_user=user.username)
