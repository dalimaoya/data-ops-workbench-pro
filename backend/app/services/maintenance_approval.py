"""Approval helpers shared by data-maintenance write operations."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import ApprovalRequest, SystemSetting, TableConfig, _now_bjt
from app.utils.audit import log_operation


def get_username(user) -> str:
    if user and hasattr(user, "username"):
        return user.username
    return "system"


def needs_approval(db: Session, user) -> bool:
    if not user or not hasattr(user, "role") or user.role == "admin":
        return False
    row = db.query(SystemSetting).filter(
        SystemSetting.setting_key == "approval_enabled"
    ).first()
    return row is not None and row.setting_value == "true"


def create_approval_request(
    db: Session,
    user,
    table_config_id: int,
    request_type: str,
    import_task_id: Optional[int] = None,
    request_data_json: Optional[str] = None,
) -> dict:
    table_config = db.query(TableConfig).filter(TableConfig.id == table_config_id).first()
    approval = ApprovalRequest(
        import_task_id=import_task_id,
        table_config_id=table_config_id,
        request_type=request_type,
        request_data_json=request_data_json,
        requested_by=get_username(user),
        request_time=_now_bjt(),
        status="pending",
        structure_hash_at_request=table_config.structure_version_hash if table_config else None,
    )
    db.add(approval)
    db.flush()
    log_operation(
        db,
        "审批流",
        "提交审批",
        "success",
        target_id=approval.id,
        target_name=table_config.table_name if table_config else None,
        message="用户 %s 提交 %s 审批" % (get_username(user), request_type),
        operator=get_username(user),
    )
    db.commit()
    return {
        "approval_required": True,
        "approval_id": approval.id,
        "status": "pending",
        "message": t("data_maintenance.submitted_for_approval"),
    }
