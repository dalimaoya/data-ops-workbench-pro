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
    list_data_reviews,
    list_task_periods,
    remind_task,
    resolve_data_review,
    run_data_review,
)
from app.utils.audit import log_operation
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/data-review", tags=["数据审查"])


class RemindRequest(BaseModel):
    folder_id: Optional[int] = None


class ReviewRunRequest(BaseModel):
    task_id: int
    review_type: str
    period_id: Optional[int] = None
    folder_id: Optional[int] = None


class ReviewResolveRequest(BaseModel):
    comment: Optional[str] = None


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


@router.post("/reviews")
def api_run_review(
    body: ReviewRunRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = run_data_review(db, user=user, task_id=body.task_id, review_type=body.review_type,
                              period_id=body.period_id, folder_id=body.folder_id)
        log_operation(db, "数据审查", "巡检", "success", target_id=row.id, target_code=row.review_code,
                      message=f"{body.review_type} 巡检 → {row.review_status}",
                      operator=user.username, project_id=row.project_id)
        db.commit()
        return {"id": row.id, "review_code": row.review_code, "review_type": row.review_type,
                "review_status": row.review_status, "severity": row.severity}
    except FormFillError as exc:
        db.rollback()
        _raise(exc)


@router.get("/reviews")
def api_list_reviews(
    task_id: int,
    review_status: Optional[str] = Query(None),
    review_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_data_reviews(db, user=user, task_id=task_id,
                                 review_status=review_status, review_type=review_type)
    except FormFillError as exc:
        _raise(exc)


@router.put("/reviews/{review_id}/resolve")
def api_resolve_review(
    review_id: int,
    body: ReviewResolveRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = resolve_data_review(db, user=user, review_id=review_id, comment=body.comment)
        log_operation(db, "数据审查", "处置", "success", target_id=row.id, target_code=row.review_code,
                      message=f"巡检 {row.review_code} 处置为 resolved",
                      operator=user.username, project_id=row.project_id)
        db.commit()
        return {"id": row.id, "review_code": row.review_code, "review_status": row.review_status}
    except FormFillError as exc:
        db.rollback()
        _raise(exc)
