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
    """返回一个 FastAPI Depends 对象。cap 关闭时抛 403。"""

    def _check(db: Session = Depends(get_db)) -> None:
        if not is_enabled(cap, db=db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Feature {cap.value} is not enabled",
            )

    return Depends(_check)
