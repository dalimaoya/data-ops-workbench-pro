"""Capability 服务层:is_enabled / set_enabled / 列表查询。

W1 scaffold:直接读 DB,简单可靠;后续若热点路径命中可加缓存。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capability.models import CapabilityStatus
from app.capability.registry import (
    CAPABILITY_META,
    Capability,
    CapabilityMeta,
    get_meta,
)
from app.database import SessionLocal


def _with_db(db: Session | None) -> tuple[Session, bool]:
    if db is not None:
        return db, False
    return SessionLocal(), True


def is_enabled(cap: Capability | str, db: Session | None = None) -> bool:
    """判断某 cap 当前是否启用。

    DB 无记录时退回 registry 的 default_enabled(通常是启动同步未跑完的兜底)。
    Registry 无记录 → False(未知 cap,一律禁用)。
    """
    cap_key = cap.value if isinstance(cap, Capability) else cap

    try:
        cap_enum = Capability(cap_key)
    except ValueError:
        return False

    session, owned = _with_db(db)
    try:
        row = session.execute(
            select(CapabilityStatus).where(CapabilityStatus.cap_key == cap_key)
        ).scalar_one_or_none()
        if row is None:
            return get_meta(cap_enum).default_enabled
        return bool(row.enabled)
    finally:
        if owned:
            session.close()


def set_enabled(
    cap: Capability | str,
    enabled: bool,
    db: Session,
    updated_by: int | None = None,
    note: str | None = None,
) -> CapabilityStatus:
    """启用/停用某 cap。超管专用,调用方负责鉴权。"""
    cap_key = cap.value if isinstance(cap, Capability) else cap
    row = db.execute(
        select(CapabilityStatus).where(CapabilityStatus.cap_key == cap_key)
    ).scalar_one_or_none()

    if row is None:
        row = CapabilityStatus(cap_key=cap_key, enabled=enabled, updated_by=updated_by, note=note)
        db.add(row)
    else:
        row.enabled = enabled
        row.updated_by = updated_by
        row.note = note

    db.commit()
    db.refresh(row)
    return row


def list_all(db: Session) -> list[dict]:
    """管理页用:所有 Registry 已知 cap + 当前状态(meta + enabled + 修改信息)。"""
    rows = db.execute(select(CapabilityStatus)).scalars().all()
    status_by_key = {r.cap_key: r for r in rows}

    result: list[dict] = []
    for cap, meta in CAPABILITY_META.items():
        row = status_by_key.get(cap.value)
        result.append(
            {
                "cap_key": cap.value,
                "name": meta.name,
                "l1": meta.l1,
                "l2": meta.l2,
                "default_enabled": meta.default_enabled,
                "enabled": bool(row.enabled) if row else meta.default_enabled,
                "updated_by": row.updated_by if row else None,
                "updated_at": row.updated_at.isoformat() if row else None,
                "note": row.note if row else None,
                "deprecated": bool(row.deprecated) if row else False,
            }
        )

    # DB 中存在但 Registry 缺失的 → deprecated,追加到尾部
    known = {cap.value for cap in CAPABILITY_META}
    for key, row in status_by_key.items():
        if key in known:
            continue
        result.append(
            {
                "cap_key": key,
                "name": key,
                "l1": "(已废弃)",
                "l2": "(已废弃)",
                "default_enabled": False,
                "enabled": bool(row.enabled),
                "updated_by": row.updated_by,
                "updated_at": row.updated_at.isoformat(),
                "note": row.note,
                "deprecated": True,
            }
        )

    return result


def status_map(db: Session) -> dict[str, bool]:
    """前端 Provider 用:key → enabled 最小投影。"""
    rows = db.execute(select(CapabilityStatus)).scalars().all()
    status_by_key: dict[str, bool] = {r.cap_key: bool(r.enabled) for r in rows}

    result: dict[str, bool] = {}
    for cap, meta in CAPABILITY_META.items():
        result[cap.value] = status_by_key.get(cap.value, meta.default_enabled)
    return result


def require_cap_or_400(
    cap: Capability, db: Session, *, detail: str | None = None
) -> None:
    """服务层 helper:若 cap 关闭,抛 HTTPException(400)。

    用于"功能类 cap"的写入拦截 — 关闭时不阻塞读,只拒绝写入非默认值。
    与路由层的 `require_capability`(Depends 形式,关闭抛 403)互补。
    """
    from fastapi import HTTPException, status

    if not is_enabled(cap, db=db):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail or f"{cap.value}.disabled",
        )


__all__ = [
    "Capability",
    "CapabilityMeta",
    "is_enabled",
    "set_enabled",
    "list_all",
    "status_map",
    "require_cap_or_400",
]
