"""@require_capability:FastAPI 依赖注入形式的能力开关。

用法:
    @router.get(
        "/fill-tasks/my",
        dependencies=[require_capability(Capability.FILL_MY_TASKS)],
    )
    def my_fill_tasks(...): ...
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.capability.registry import Capability
from app.capability.service import is_enabled
from app.database import get_db


def require_capability(cap: Capability):
    """返回一个 FastAPI Depends 对象。

    门禁 = admin 开关 AND license 授权(P6 桥接):
    - admin 关闭          → 403(超管 kill-switch,"找管理员")
    - admin 开但 license 未授权 → 402(付费墙,"需升级");license 层 fail-open
    """

    def _check(db: Session = Depends(get_db)) -> None:
        if not is_enabled(cap, db=db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Feature {cap.value} is not enabled",
            )
        # 惰性导入,彻底规避 app.capability 包初始化期的潜在循环
        from app.capability.entitlement import license_entitled

        if not license_entitled(cap, db):
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"license.module_not_included:{cap.value}",
            )

    return Depends(_check)
