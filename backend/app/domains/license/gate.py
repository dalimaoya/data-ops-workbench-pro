"""Unified offline-license gate.

Three enforcement points — require_module / require_capacity / gate_plugin — over a
single re-evaluated LicenseState. IRON RULE: when no license row exists (or it is
invalid/tampered/fingerprint-mismatched) the gate is a NO-OP and behavior equals the
baseline. Capacity/expiry only block NEW creation; existing rows are never touched;
login/export/rollback are never locked.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException

from app.database import get_db
from app.models import LicenseGrant, ProjectSpace, UserAccount, _now_bjt
from app.domains.license.fingerprint import fingerprint_match, fingerprint_match_any
from app.domains.license.verify import PRODUCT, verify_license_signature
from app.i18n import t


# ── LICENSE_MODE(定义在 license 域,gate 与 capability 桥接共用;放这里避免 entitlement↔gate 循环)──
# legacy_open:无 license/失效 → 行为 == 今天(全功能)。存量部署默认,零行为变化。
# freemium  :无 license/失效 → 付费能力/插件关闭,只剩免费档别。新装走这个。
LEGACY_OPEN = "legacy_open"
FREEMIUM = "freemium"
_VALID_MODES = {LEGACY_OPEN, FREEMIUM}
_mode_override: Optional[str] = None


def set_license_mode_override(mode: Optional[str]) -> None:
    """测试钩子:覆盖 LICENSE_MODE,免动环境变量。"""
    global _mode_override
    _mode_override = mode


def license_mode() -> str:
    if _mode_override is not None:
        return _mode_override
    m = (os.environ.get("LICENSE_MODE") or LEGACY_OPEN).strip().lower()
    return m if m in _VALID_MODES else LEGACY_OPEN


@dataclass
class LicenseState:
    present: bool
    status: str  # active | grace | expired | invalid (placeholder "active" when absent)
    license_no: Optional[str] = None
    max_projects: Optional[int] = None
    max_users: Optional[int] = None
    modules: set = field(default_factory=set)
    plugin_keys: set = field(default_factory=set)
    feature_flags: dict = field(default_factory=dict)
    expires_at: Optional[datetime] = None
    grace_until: Optional[datetime] = None
    fingerprint_ok: bool = True
    reason: Optional[str] = None
    stage: Optional[str] = None  # TRIAL | FORMAL(来自 body.stage 或 metadata.stage)


_state_cache: Optional[LicenseState] = None


def clear_license_cache() -> None:
    global _state_cache
    _state_cache = None


def get_active_license(db) -> Optional[LicenseGrant]:
    return (
        db.query(LicenseGrant)
        .filter(LicenseGrant.is_deleted == 0)
        .order_by(LicenseGrant.issued_at.desc(), LicenseGrant.id.desc())
        .first()
    )


load_active_license = get_active_license


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def _now() -> datetime:
    return _now_bjt().replace(tzinfo=None)


def _read_stage(body: dict) -> Optional[str]:
    """stage 可在 body 顶层或 v2 的 metadata 里。"""
    s = body.get("stage")
    if not s and isinstance(body.get("metadata"), dict):
        s = body["metadata"].get("stage")
    return s or None


def fingerprint_ok_for(body: dict) -> bool:
    """机器码是否匹配。通配 '*'(试用/不绑定)恒匹配;否则 servers[] 成员 或 标量。"""
    mf = body.get("machine_fingerprint") or ""
    servers = body.get("servers")
    servers_list = servers if isinstance(servers, list) else []
    if mf == "*" or "*" in servers_list:
        return True
    if servers_list:
        return fingerprint_match_any(servers_list)
    return fingerprint_match(mf)


# 内部别名(供 _evaluate 调用)
_fingerprint_ok = fingerprint_ok_for


def _evaluate(db) -> LicenseState:
    row = get_active_license(db)
    if row is None:
        return LicenseState(present=False, status="active")  # absent -> no-op
    try:
        body = json.loads(row.raw_payload_json or "{}")
    except Exception:
        body = {}
    if not verify_license_signature(body, row.signature):
        return LicenseState(present=True, status="invalid", license_no=row.license_no, fingerprint_ok=False, reason="signature")
    if body.get("product") != PRODUCT:
        return LicenseState(present=True, status="invalid", license_no=row.license_no, reason="product")
    if not _fingerprint_ok(body):
        return LicenseState(present=True, status="invalid", license_no=row.license_no, fingerprint_ok=False, reason="fingerprint")
    stage = _read_stage(body)
    expires = _naive(row.expires_at)
    grace_until = (expires + timedelta(days=row.grace_days)) if expires else None
    now = _now()
    if expires is None or now <= expires:
        status = "active"
    elif grace_until and now <= grace_until:
        status = "grace"
    else:
        status = "expired"
    return LicenseState(
        present=True, status=status, license_no=row.license_no,
        max_projects=row.max_projects, max_users=row.max_users,
        modules=set(json.loads(row.modules_json or "[]")),
        plugin_keys=set(json.loads(row.plugin_keys or "[]")),
        feature_flags=json.loads(row.feature_flags_json or "{}"),
        expires_at=expires, grace_until=grace_until, fingerprint_ok=True, stage=stage,
    )


def get_license_state(db) -> LicenseState:
    """Cached state. Re-derives only the time-based status on cache hits (no re-verify),
    so a long-running process correctly crosses the grace/expiry boundary."""
    global _state_cache
    if _state_cache is None:
        _state_cache = _evaluate(db)
        return _state_cache
    st = _state_cache
    if st.present and st.fingerprint_ok and st.status in ("active", "grace") and st.expires_at is not None:
        now = _now()
        if now <= st.expires_at:
            st.status = "active"
        elif st.grace_until and now <= st.grace_until:
            st.status = "grace"
        else:
            st.status = "expired"
    return st


def _plugin_in_modules(plugin_id: str, modules: set) -> bool:
    return plugin_id in modules


def gate_plugin(plugin_id: str, base_authorized: bool, db) -> bool:
    """Tighten plugin authorization by license; never widen. Absent/invalid -> base unchanged."""
    if not base_authorized:
        return False
    try:
        st = get_license_state(db)
    except Exception:
        return base_authorized
    if not st.present or st.status == "invalid":
        # 无 license / 失效:按 mode 回退,与 capability 桥接保持一致。
        # legacy_open → base 不变(IRON RULE);freemium → 扩展插件视为付费,无 license 即关。
        return base_authorized if license_mode() == LEGACY_OPEN else False
    return plugin_id in st.plugin_keys or _plugin_in_modules(plugin_id, st.modules)


def _audit_block(db, kind: str, op_type: str, detail) -> None:
    from app.utils.audit import log_operation
    log_operation(db, "授权管理", op_type, "blocked", target_name=kind,
                  message=f"{kind}: {detail}", operator="system")


def enforce_module(db, name: str) -> None:
    st = get_license_state(db)
    if not st.present or st.status == "invalid":
        return  # no-op
    if st.status == "grace":
        return  # read continues during grace
    if st.status == "expired":
        raise HTTPException(402, t("license.module_expired", name=name))
    if name not in st.modules:  # active
        raise HTTPException(402, t("license.module_not_included", name=name))


def _count(db, kind: str) -> int:
    if kind == "projects":
        return db.query(ProjectSpace).filter(ProjectSpace.is_deleted == 0).count()
    return db.query(UserAccount).count()


def enforce_capacity(db, kind: str) -> None:
    st = get_license_state(db)
    if not st.present or st.status == "invalid":
        return  # no-op
    if st.status in ("grace", "expired"):
        _audit_block(db, kind, "capacity_block", st.status)
        db.commit()
        raise HTTPException(402, t("license.capacity_blocked_status", status=st.status))
    limit = st.max_projects if kind == "projects" else st.max_users
    if limit is not None and _count(db, kind) >= limit:
        _audit_block(db, kind, "capacity_exceeded", limit)
        db.commit()
        raise HTTPException(402, t("license.capacity_limit_reached", limit=limit))


def require_module(name: str):
    def _dep(db=Depends(get_db)):
        enforce_module(db, name)
    return _dep


def require_capacity(kind: str):
    def _dep(db=Depends(get_db)):
        enforce_capacity(db, kind)
    return _dep
