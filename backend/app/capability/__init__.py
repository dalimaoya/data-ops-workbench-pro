"""Capability 能力开关层(吸收自 smart-data-platform)。

两层模型:registry.py(硬编码已知 cap)+ capability_status 表(运行时启停状态),
启动时 sync_registry_to_db 同步。超管可在管理页启停任意非核心能力,
关闭后:路由层 require_capability → 403;服务层 require_cap_or_400 → 400。
与 RBAC 正交(关闭只挡写/功能,不动角色)。
"""
from app.capability.decorators import require_capability
from app.capability.registry import (
    CAPABILITY_META,
    Capability,
    CapabilityMeta,
    all_capabilities,
    get_meta,
)
from app.capability.service import (
    is_enabled,
    list_all,
    require_cap_or_400,
    set_enabled,
    status_map,
)

__all__ = [
    "Capability",
    "CapabilityMeta",
    "CAPABILITY_META",
    "all_capabilities",
    "get_meta",
    "is_enabled",
    "set_enabled",
    "list_all",
    "status_map",
    "require_capability",
    "require_cap_or_400",
]
