"""License → Capability 桥接(P6 / Phase 1)。

不新建第四道门:让 license 的「模块授权」喂现有 capability 门禁。

    effective_enabled(cap) = admin_toggle(cap)  AND  license_mask(cap)

设计要点:
- 绝大多数 cap 是免费档(不属于任何付费模块)→ license_mask 恒 True。
- 少数付费 cap 归属某个 license 模块码(见 MODULE_CAPS)→ 由 license 决定。
- `LICENSE_MODE` 化解 IRON RULE 与付费墙的根本张力:
    legacy_open(默认 · 存量部署):无 license / 失效 → 付费 cap 也 True(== 今天全开,零行为变化)
    freemium(新装):            无 license / 失效 → 付费 cap False(只剩免费档)
- IRON RULE 仍守:license 异常**绝不反向多锁**,失效一律按 mode 默认回退,不比"无 license"更严。
- fail-open:license 层抛任何错都按"已授权"放行,绝不打断既有鉴权(对齐 gate_plugin 的 try/except)。
"""
from __future__ import annotations

import os
from typing import Optional

from sqlalchemy.orm import Session

from app.capability import service as cap_service
from app.capability.registry import Capability
from app.domains.license import gate


# ── 付费模块码 → capability 集合(单一真相源;不在表里的 cap 一律免费档) ──
# 注:registry 现有 53 个 cap 绝大多数是免费档 MVP;AI 填报 / 审批设计器 / 智能导入插件 /
# 平台备份 / 多渠道推送 等付费特性目前**还没有 cap key**(它们是路由/插件级),补 key 后
# 在此登记 —— 属 Phase 2。本表先把"已有 cap key 的付费项"接上,机制即全链路就位。
MODULE_CAPS: dict[str, frozenset] = {
    # Pro:周期/定时下发 + 任务模板
    "mod.task.pro": frozenset({
        Capability.FILL_SCHEDULED_DISPATCH,
        Capability.FILL_TASK_TEMPLATE,
    }),
    # Pro:多 DB 类型(MySQL/PG/…;免费档仅 SQLite)
    "mod.data.pro": frozenset({
        Capability.DATASOURCE_MULTI_DB,
    }),
    # Enterprise:数据脱敏 / 字段敏感度
    "mod.masking": frozenset({
        Capability.FIELD_SENSITIVITY,
    }),
    # Enterprise:审计导出 / 鉴权留痕 / 模板防篡改
    "mod.audit.export": frozenset({
        Capability.AUDIT_AUTHZ_TRACE,
        Capability.AUDIT_REPORT,
        Capability.TEMPLATE_ANTI_TAMPER,
    }),
}

# 反向索引:cap → 所属付费模块码(不在表里 = 免费)
_CAP_TO_MODULE: dict[Capability, str] = {
    cap: mod for mod, caps in MODULE_CAPS.items() for cap in caps
}
# 所有付费 cap 的并集
PAID_CAPS: frozenset = frozenset(_CAP_TO_MODULE.keys())

LEGACY_OPEN = "legacy_open"
FREEMIUM = "freemium"
_VALID_MODES = {LEGACY_OPEN, FREEMIUM}
_mode_override: Optional[str] = None


def set_license_mode_override(mode: Optional[str]) -> None:
    """测试钩子:覆盖 LICENSE_MODE,免动环境变量。"""
    global _mode_override
    _mode_override = mode


def license_mode() -> str:
    """当前授权模式。优先测试覆盖 → 环境变量 LICENSE_MODE → 默认 legacy_open(存量安全)。"""
    if _mode_override is not None:
        return _mode_override
    m = (os.environ.get("LICENSE_MODE") or LEGACY_OPEN).strip().lower()
    return m if m in _VALID_MODES else LEGACY_OPEN


def cap_module(cap) -> Optional[str]:
    """cap 所属付费模块码;免费 cap / 未知 cap → None。"""
    if not isinstance(cap, Capability):
        try:
            cap = Capability(cap)
        except ValueError:
            return None
    return _CAP_TO_MODULE.get(cap)


def is_paid_cap(cap) -> bool:
    return cap_module(cap) is not None


def _paid_cap_entitled(module: str, db: Session) -> bool:
    """已知属于 `module` 的付费 cap,在当前 license 下是否被授权。"""
    st = gate.get_license_state(db)
    present_valid = st.present and st.status != "invalid"
    if not present_valid:
        # 无 license 或失效:按 mode 回退(IRON RULE — 不比"无 license"更严)
        return license_mode() == LEGACY_OPEN
    if st.status == "grace":
        return True            # 宽限期:读/功能继续(对齐 enforce_module 宽限放行)
    if st.status == "expired":
        return False           # 过期:付费功能停用,降级到免费档
    return module in st.modules  # active:模块在授权清单内才放行


def license_entitled(cap, db: Session) -> bool:
    """单 cap 的 license 掩码。免费 cap 恒 True;付费 cap 看 license。

    fail-open:license 层抛任何错都返回 True(已授权),绝不打断既有鉴权。
    """
    mod = cap_module(cap)
    if mod is None:
        return True
    try:
        return _paid_cap_entitled(mod, db)
    except Exception:
        return True


def license_entitlement_mask(db: Session) -> dict[str, bool]:
    """每个 cap_key 的 license 掩码字典(免费恒 True,付费看 license,fail-open)。"""
    return {cap.value: license_entitled(cap, db) for cap in Capability}


def effective_status_map(db: Session) -> dict[str, bool]:
    """前端 Provider 用:effective = admin_toggle AND license_mask。"""
    admin = cap_service.status_map(db)
    mask = license_entitlement_mask(db)
    return {k: bool(admin.get(k, False) and mask.get(k, True)) for k in admin}


def effective_is_enabled(cap, db: Session) -> bool:
    """admin 开 且 license 授权。license 层 fail-open。"""
    if not cap_service.is_enabled(cap, db=db):
        return False
    return license_entitled(cap, db)


__all__ = [
    "MODULE_CAPS",
    "PAID_CAPS",
    "LEGACY_OPEN",
    "FREEMIUM",
    "set_license_mode_override",
    "license_mode",
    "cap_module",
    "is_paid_cap",
    "license_entitled",
    "license_entitlement_mask",
    "effective_status_map",
    "effective_is_enabled",
]
