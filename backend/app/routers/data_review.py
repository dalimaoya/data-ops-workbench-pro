"""P2 data-review endpoints: task completion rate, integrity, and period list (read-only)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.form_fill import (
    FormFillError,
    compute_task_completion_rate,
    compute_task_integrity,
    list_task_periods,
)
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/data-review", tags=["数据审查"])


def _raise(exc: FormFillError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/completion-rate")
def api_completion_rate(
    task_id: int,
    period_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return compute_task_completion_rate(db, user=user, task_id=task_id, period_id=period_id)
    except FormFillError as exc:
        _raise(exc)


@router.get("/integrity")
def api_integrity(
    task_id: int,
    period_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return compute_task_integrity(db, user=user, task_id=task_id, period_id=period_id)
    except FormFillError as exc:
        _raise(exc)


@router.get("/periods")
def api_periods(
    task_id: int,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_task_periods(db, user=user, task_id=task_id, status=status)
    except FormFillError as exc:
        _raise(exc)
