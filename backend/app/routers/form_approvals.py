"""P3 fill-domain approval endpoints (/api/form-approval). Separate from the ops /api/approvals chain."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.form_fill import (
    FormFillError,
    decide_fill_approval,
    get_fill_approval,
    list_fill_approvals,
    submission_to_item,
)
from app.utils.audit import log_operation
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/form-approval", tags=["数据审批"])

_ACTION_LABEL = {"approve": "审批通过", "return": "退回填报", "reject": "驳回填报"}


class FillApprovalDecideRequest(BaseModel):
    action: str
    comment: Optional[str] = None
    row_decisions: Optional[list[dict[str, Any]]] = None


def _raise(exc: FormFillError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/approvals")
def api_list_approvals(
    project_id: Optional[int] = None,
    task_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    status: Optional[str] = Query(None),
    mine: bool = False,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_fill_approvals(db, user=user, project_id=project_id, task_id=task_id,
                                   folder_id=folder_id, status=status, mine=mine)
    except FormFillError as exc:
        _raise(exc)


@router.get("/approvals/{approval_id}")
def api_get_approval(
    approval_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return get_fill_approval(db, user=user, approval_id=approval_id)
    except FormFillError as exc:
        _raise(exc)


@router.post("/approvals/{approval_id}/decide")
def api_decide_approval(
    approval_id: int,
    body: FillApprovalDecideRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        item = get_fill_approval(db, user=user, approval_id=approval_id)  # view-gates + resolves target
        row = decide_fill_approval(
            db, user=user, submission_id=item["target_id"], action=body.action,
            comment=body.comment, row_decisions=body.row_decisions,
        )
        log_operation(
            db, "数据审批", _ACTION_LABEL.get(body.action, "审批决策"), "success",
            target_id=approval_id, target_code=item.get("approval_code"),
            message=f"填报审批 {item.get('approval_code')} → {body.action}",
            operator=user.username, project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise(exc)
