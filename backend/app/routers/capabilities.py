"""Capability 能力开关管理 API(吸收自 smart-data-platform,适配 PRIMARY 鉴权)。

- GET  /api/capability/status   前端 Provider 启动拉取(公开:登录页也要读 cap.auth.captcha 决定 UI)
- GET  /api/capability/all      管理页全集 meta+状态(admin/superadmin)
- PATCH /api/capability/{key}   启停(superadmin 专属;updated_by 写当前 user.id)
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.capability import service as cap_service
from app.capability.registry import Capability
from app.database import get_db
from app.models import UserAccount
from app.utils.auth import require_role

router = APIRouter(prefix="/api/capability", tags=["能力开关"])


class CapabilityPatchIn(BaseModel):
    enabled: bool
    note: Optional[str] = None


class CapabilityStatusOut(BaseModel):
    cap_key: str
    name: str
    l1: str
    l2: str
    default_enabled: bool
    enabled: bool
    updated_by: Optional[int] = None
    updated_at: Optional[str] = None
    note: Optional[str] = None
    deprecated: bool = False


@router.get("/status")
def get_status(db: Session = Depends(get_db)) -> dict[str, bool]:
    """前端 Provider 启动时拉取 key→enabled 投影。公开(登录页也要读)。"""
    return cap_service.status_map(db)


@router.get("/all", response_model=list[CapabilityStatusOut])
def list_all(
    db: Session = Depends(get_db),
    _user: UserAccount = Depends(require_role("admin")),
) -> list[CapabilityStatusOut]:
    """管理页:meta + 状态全集(admin/superadmin 可见)。"""
    return [CapabilityStatusOut(**row) for row in cap_service.list_all(db)]


@router.patch("/{cap_key}", response_model=CapabilityStatusOut)
def patch_capability(
    cap_key: str,
    payload: CapabilityPatchIn,
    actor: UserAccount = Depends(require_role("superadmin")),
    db: Session = Depends(get_db),
) -> CapabilityStatusOut:
    """启用/停用(superadmin 专属)。updated_by 写入当前 user.id。"""
    try:
        cap = Capability(cap_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown capability: {cap_key}") from exc

    cap_service.set_enabled(cap, enabled=payload.enabled, db=db, updated_by=actor.id, note=payload.note)

    for row in cap_service.list_all(db):
        if row["cap_key"] == cap_key:
            return CapabilityStatusOut(**row)
    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "capability row not found after update")
