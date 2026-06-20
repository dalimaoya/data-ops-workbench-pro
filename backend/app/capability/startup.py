"""应用启动时把 Registry 同步到 DB。

规则(见 03-Capability技术设计.md):
- Registry 有、DB 无 → 插入,enabled = default_enabled
- DB 有、Registry 无 → 标记 deprecated,**不删数据**
- 两边都有 → DB 为准(不覆盖运行时状态)
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capability.models import CapabilityStatus
from app.capability.registry import CAPABILITY_META

logger = logging.getLogger(__name__)


def sync_registry_to_db(db: Session) -> dict[str, int]:
    """返回 inserted / deprecated 计数,方便启动日志观测。"""
    existing_rows = db.execute(select(CapabilityStatus)).scalars().all()
    existing_by_key = {r.cap_key: r for r in existing_rows}
    registry_keys = {cap.value for cap in CAPABILITY_META}

    inserted = 0
    for cap, meta in CAPABILITY_META.items():
        if cap.value in existing_by_key:
            row = existing_by_key[cap.value]
            if row.deprecated:
                row.deprecated = False  # Registry 重新登记则解除 deprecated
            continue
        db.add(
            CapabilityStatus(
                cap_key=cap.value,
                enabled=meta.default_enabled,
                deprecated=False,
            )
        )
        inserted += 1

    deprecated = 0
    for key, row in existing_by_key.items():
        if key in registry_keys:
            continue
        if not row.deprecated:
            row.deprecated = True
            deprecated += 1

    db.commit()
    logger.info(
        "capability registry synced: inserted=%d, deprecated=%d, total_registry=%d",
        inserted,
        deprecated,
        len(registry_keys),
    )
    return {"inserted": inserted, "deprecated": deprecated, "total": len(registry_keys)}
