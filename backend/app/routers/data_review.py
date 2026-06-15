"""P2 data-review endpoints: task completion rate, integrity, and period list (read-only)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.form_fill import (
    FormFillError,
    compute_task_completion_rate,
    compute_task_integrity,
    list_task_periods,
    remind_task,
)
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/data-review", tags=["数据审查"])


class RemindRequest(BaseModel):
    folder_id: Optional[int] = None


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


@router.post("/{task_id}/remind")
def api_remind(
    task_id: int,
    body: RemindRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    # manage_form gated inside remind_task; the reminder_log rows are the audit trail.
    try:
        result = remind_task(db, user=user, task_id=task_id, folder_id=body.folder_id)
        db.commit()
        return result
    except FormFillError as exc:
        db.rollback()
        _raise(exc)
