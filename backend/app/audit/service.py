"""审计服务层(吸收自 smart-data-platform,PRIMARY 适配)。

PRIMARY 的 SystemOperationLog.operator_user 是字符串(非 FK),故比 SMART 简单:
直接写用户名快照,无需 resolve_user_snapshot / FK 迁移。
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import SystemOperationLog, _now_bjt


def log(
    db: Session,
    *,
    module: str,
    op_type: str,
    target_type: Optional[str] = None,  # 仅信息性,PRIMARY 不单列存(module 已表达分类)
    target_id: Optional[int] = None,
    target_name: Optional[str] = None,
    status: str = "success",
    detail: Optional[str] = None,
    request_method: Optional[str] = None,
    request_path: Optional[str] = None,
    request_params_json: Optional[str] = None,
    operator_user: str = "(anonymous)",
    operator_ip: Optional[str] = None,
    authz_cap_key: Optional[str] = None,
    project_id: Optional[int] = 1,
) -> SystemOperationLog:
    row = SystemOperationLog(
        project_id=project_id or 1,
        operation_type=op_type,
        operation_module=module,
        target_id=target_id,
        target_name=target_name,
        operation_status=status,
        operation_message=detail,
        request_method=request_method,
        request_path=request_path,
        request_params_json=request_params_json,
        operator_user=operator_user,
        operator_ip=operator_ip,
        authz_cap_key=authz_cap_key,
        created_at=_now_bjt(),
    )
    db.add(row)
    db.commit()
    return row
