"""Capability 运行时状态表。

Registry(硬编码)与 DB(运行时状态)两层,启动时同步,见 startup.py。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CapabilityStatus(Base):
    __tablename__ = "capability_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cap_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # W9 P0-1 · 审计字段:删用户 → SET NULL
    updated_by: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    deprecated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
