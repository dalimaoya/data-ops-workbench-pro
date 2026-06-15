"""Approval workflow endpoints (v2.2)."""

from __future__ import annotations
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import false, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ApprovalRequest, SystemSetting, TableConfig,
    DatasourceConfig, UserAccount, _now_bjt,
)
from app.utils.auth import get_current_user, require_role
from app.utils.audit import log_operation
from app.i18n import t
from app.services.approval_execution import (
    ApprovalExecutionError,
    approval_action_for_request_type,
    execute_approved_operation,
)
from app.services.maintenance_lookup import (
    MaintenanceLookupError,
    ensure_table_config_permission,
    get_table_config,
)
from app.services.project_permissions import apply_table_config_resource_permission_filter, is_admin_scope
from app.services.table_config_listing import build_permitted_table_query

router = APIRouter(prefix="/api", tags=["审批流"])


# ── Settings ──

@router.get("/settings/approval-enabled")
def get_approval_enabled(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    row = db.query(SystemSetting).filter(
        SystemSetting.setting_key == "approval_enabled"
    ).first()
    enabled = row.setting_value == "true" if row else False
    return {"approval_enabled": enabled}


@router.put("/settings/approval-enabled")
def set_approval_enabled(
    body: dict,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    enabled = body.get("approval_enabled", False)
    row = db.query(SystemSetting).filter(
        SystemSetting.setting_key == "approval_enabled"
    ).first()
    if row:
        row.setting_value = "true" if enabled else "false"
        row.updated_at = _now_bjt()
    else:
        db.add(SystemSetting(
            setting_key="approval_enabled",
            setting_value="true" if enabled else "false",
        ))
    log_operation(
        db, "系统设置", "审批流开关", "success",
        message="审批流开关设置为: %s" % ("启用" if enabled else "关闭"),
        operator=user.username,
    )
    db.commit()
    return {"approval_enabled": enabled}


# ── Helpers ──

def is_approval_enabled(db: Session) -> bool:
    row = db.query(SystemSetting).filter(
        SystemSetting.setting_key == "approval_enabled"
    ).first()
    return row is not None and row.setting_value == "true"


def needs_approval(db: Session, user: UserAccount) -> bool:
    """Check if this user's operations need approval."""
    if user.role in ("admin", "superadmin"):
        return False
    return is_approval_enabled(db)


def _send_external_approval_notification(message: str) -> None:
    try:
        from app.plugins.plugin_notification_push.routers import send_notification_safe

        send_notification_safe("approval", message)
    except Exception:
        pass


def _approval_table_name(table_config: Optional[TableConfig]) -> str:
    if not table_config:
        return "未知"
    return table_config.table_alias or table_config.table_name


def _approval_required_action(request_type: str) -> str:
    try:
        return approval_action_for_request_type(request_type)
    except ApprovalExecutionError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


def _reviewable_table_ids(db: Session, user: UserAccount) -> list[int]:
    if is_admin_scope(user):
        return []
    query = build_permitted_table_query(db, user)
    if query is None:
        return []
    query = apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=None,
        action="approve",
    )
    return [int(row[0]) for row in query.with_entities(TableConfig.id).all()]


def _get_approval_table(db: Session, approval: ApprovalRequest) -> TableConfig:
    table_config = db.query(TableConfig).filter(
        TableConfig.id == approval.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if not table_config:
        raise HTTPException(404, t("approval.not_found"))
    return table_config


def _ensure_approval_reviewer(db: Session, approval: ApprovalRequest, user: UserAccount) -> TableConfig:
    table_config = _get_approval_table(db, approval)
    if is_admin_scope(user):
        return table_config
    try:
        ensure_table_config_permission(db, table_config, user, action="approve")
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return table_config


def _can_review_approval(db: Session, approval: ApprovalRequest, user: UserAccount) -> bool:
    if is_admin_scope(user):
        return True
    try:
        _ensure_approval_reviewer(db, approval, user)
        return True
    except HTTPException:
        return False


# ── Schemas ──

class ApprovalCreateRequest(BaseModel):
    import_task_id: Optional[int] = None
    table_config_id: int
    request_type: str  # writeback/delete/batch_insert/inline_update/inline_insert
    request_data_json: Optional[str] = None


class ApprovalRejectRequest(BaseModel):
    reject_reason: Optional[str] = None


# ── CRUD ──

@router.post("/approvals")
def create_approval(
    body: ApprovalCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    required_action = _approval_required_action(body.request_type)
    try:
        tc = get_table_config(db, body.table_config_id, user, action=required_action)
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    approval = ApprovalRequest(
        import_task_id=body.import_task_id,
        table_config_id=body.table_config_id,
        request_type=body.request_type,
        request_data_json=body.request_data_json,
        requested_by=user.username,
        request_time=_now_bjt(),
        status="pending",
        structure_hash_at_request=tc.structure_version_hash,
    )
    db.add(approval)
    db.flush()
    log_operation(
        db, "审批流", "提交审批", "success",
        target_id=approval.id,
        target_name=tc.table_name,
        message="用户 %s 提交 %s 审批" % (user.username, body.request_type),
        operator=user.username,
    )
    # v2.3: notify admins
    from app.utils.notifications import notify_admins
    notify_admins(
        db,
        "新审批请求",
        "用户 %s 提交了「%s」的 %s 审批请求" % (user.username, tc.table_name, body.request_type),
        ntype="info",
        related_url="/approval-center",
    )
    db.commit()
    _send_external_approval_notification(
        "新审批请求：用户 %s 提交了表「%s」的 %s 审批请求，审批ID %s" % (
            user.username,
            _approval_table_name(tc),
            body.request_type,
            approval.id,
        )
    )
    db.refresh(approval)
    return {
        "id": approval.id,
        "status": "pending",
        "message": t("approval.submitted"),
    }


@router.get("/approvals")
def list_approvals(
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    q = db.query(ApprovalRequest)
    reviewable_table_ids = _reviewable_table_ids(db, user)
    if not is_admin_scope(user):
        visibility_clauses = [ApprovalRequest.requested_by == user.username]
        if reviewable_table_ids:
            visibility_clauses.append(ApprovalRequest.table_config_id.in_(reviewable_table_ids))
        q = q.filter(or_(*visibility_clauses) if visibility_clauses else false())
    if status:
        q = q.filter(ApprovalRequest.status == status)
    total = q.count()
    rows = q.order_by(ApprovalRequest.id.desc()).offset(
        (page - 1) * page_size
    ).limit(page_size).all()

    items = []
    for r in rows:
        tc = db.query(TableConfig).filter(TableConfig.id == r.table_config_id).first()
        ds = None
        if tc:
            ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == tc.datasource_id).first()
        items.append({
            "id": r.id,
            "import_task_id": r.import_task_id,
            "table_config_id": r.table_config_id,
            "table_name": tc.table_name if tc else None,
            "table_alias": tc.table_alias if tc else None,
            "datasource_name": ds.datasource_name if ds else None,
            "request_type": r.request_type,
            "requested_by": r.requested_by,
            "request_time": r.request_time.isoformat() if r.request_time else None,
            "status": r.status,
            "approved_by": r.approved_by,
            "approve_time": r.approve_time.isoformat() if r.approve_time else None,
            "reject_reason": r.reject_reason,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "can_review": is_admin_scope(user) or r.table_config_id in reviewable_table_ids,
        })
    return {"total": total, "items": items}


@router.get("/approvals/{approval_id}")
def get_approval_detail(
    approval_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    approval = db.query(ApprovalRequest).filter(ApprovalRequest.id == approval_id).first()
    if not approval:
        raise HTTPException(404, t("approval.not_found"))
    if not is_admin_scope(user) and approval.requested_by != user.username:
        _ensure_approval_reviewer(db, approval, user)
    tc = db.query(TableConfig).filter(TableConfig.id == approval.table_config_id).first()
    ds = None
    if tc:
        ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == tc.datasource_id).first()

    # Parse request_data_json for diff preview if writeback type
    diff_preview = None
    if approval.request_type == "writeback" and approval.import_task_id:
        import os
        from app.database import DATA_DIR
        diff_file = os.path.join(DATA_DIR, "uploads", "diff_%d.json" % approval.import_task_id)
        if os.path.isfile(diff_file):
            try:
                with open(diff_file, "r", encoding="utf-8") as f:
                    diff_preview = json.load(f)
            except Exception:
                pass

    return {
        "id": approval.id,
        "import_task_id": approval.import_task_id,
        "table_config_id": approval.table_config_id,
        "table_name": tc.table_name if tc else None,
        "table_alias": tc.table_alias if tc else None,
        "datasource_name": ds.datasource_name if ds else None,
        "request_type": approval.request_type,
        "request_data_json": approval.request_data_json,
        "requested_by": approval.requested_by,
        "request_time": approval.request_time.isoformat() if approval.request_time else None,
        "status": approval.status,
        "approved_by": approval.approved_by,
        "approve_time": approval.approve_time.isoformat() if approval.approve_time else None,
        "reject_reason": approval.reject_reason,
        "structure_hash_at_request": approval.structure_hash_at_request,
        "diff_preview": diff_preview,
        "can_review": _can_review_approval(db, approval, user),
    }


@router.put("/approvals/{approval_id}/approve")
def approve_request(
    approval_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    approval = db.query(ApprovalRequest).filter(ApprovalRequest.id == approval_id).first()
    if not approval:
        raise HTTPException(404, t("approval.not_found"))
    if approval.status != "pending":
        raise HTTPException(400, t("approval.already_processed"))
    tc = _ensure_approval_reviewer(db, approval, user)

    # Check structure hash hasn't changed
    if tc and approval.structure_hash_at_request:
        if tc.structure_version_hash != approval.structure_hash_at_request:
            raise HTTPException(
                400,
                t("approval.structure_changed"),
            )

    approval.status = "approved"
    approval.approved_by = user.username
    approval.approve_time = _now_bjt()
    try:
        result = execute_approved_operation(db, approval=approval)
    except ApprovalExecutionError as e:
        db.rollback()
        log_operation(
            db, "审批流", "审批执行失败", "failed",
            target_id=approval_id,
            target_name=tc.table_name if tc else None,
            message="管理员 %s 通过 %s 的 %s 审批时执行失败：%s" % (
                user.username, approval.requested_by, approval.request_type, e.detail
            ),
            operator=user.username,
        )
        db.commit()
        raise HTTPException(e.status_code, e.detail)

    log_operation(
        db, "审批流", "审批通过", "success",
        target_id=approval.id,
        target_name=tc.table_name if tc else None,
        message="管理员 %s 通过了 %s 的 %s 审批" % (
            user.username, approval.requested_by, approval.request_type
        ),
        operator=user.username,
    )
    # v2.3: notify requester
    from app.utils.notifications import notify_user_by_username
    notify_user_by_username(
        db, approval.requested_by,
        "审批已通过",
        "您对表「%s」的 %s 审批已被管理员 %s 通过" % (
            _approval_table_name(tc), approval.request_type, user.username),
        ntype="success",
        related_url="/approval-center",
    )
    db.commit()
    _send_external_approval_notification(
        "审批已通过：管理员 %s 通过了用户 %s 对表「%s」的 %s 审批，审批ID %s" % (
            user.username,
            approval.requested_by,
            _approval_table_name(tc),
            approval.request_type,
            approval.id,
        )
    )
    return {
        "id": approval.id,
        "status": "approved",
        "message": t("approval.approved"),
        "execution_result": result,
    }


@router.put("/approvals/{approval_id}/reject")
def reject_request(
    approval_id: int,
    body: ApprovalRejectRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    approval = db.query(ApprovalRequest).filter(ApprovalRequest.id == approval_id).first()
    if not approval:
        raise HTTPException(404, t("approval.not_found"))
    if approval.status != "pending":
        raise HTTPException(400, t("approval.already_processed"))
    tc = _ensure_approval_reviewer(db, approval, user)

    approval.status = "rejected"
    approval.approved_by = user.username
    approval.approve_time = _now_bjt()
    approval.reject_reason = body.reject_reason or ""

    log_operation(
        db, "审批流", "审批拒绝", "success",
        target_id=approval.id,
        target_name=tc.table_name if tc else None,
        message="管理员 %s 拒绝了 %s 的 %s 审批，原因：%s" % (
            user.username, approval.requested_by, approval.request_type,
            body.reject_reason or "无",
        ),
        operator=user.username,
    )
    # v2.3: notify requester
    from app.utils.notifications import notify_user_by_username
    notify_user_by_username(
        db, approval.requested_by,
        "审批被拒绝",
        "您对表「%s」的 %s 审批已被拒绝，原因：%s" % (
            _approval_table_name(tc), approval.request_type, body.reject_reason or "无"),
        ntype="error",
        related_url="/approval-center",
    )
    db.commit()
    _send_external_approval_notification(
        "审批被拒绝：管理员 %s 拒绝了用户 %s 对表「%s」的 %s 审批，审批ID %s，原因：%s" % (
            user.username,
            approval.requested_by,
            _approval_table_name(tc),
            approval.request_type,
            approval.id,
            body.reject_reason or "无",
        )
    )
    return {
        "id": approval.id,
        "status": "rejected",
        "message": t("approval.rejected"),
    }
