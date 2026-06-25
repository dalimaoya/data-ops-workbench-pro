"""P6 Phase 1: license → capability 桥接 (entitlement.py)。

核心不变性:**legacy_open(默认)+ 无 license == 今天**(effective == admin status_map),
保证存量部署零行为变化;freemium 下付费 cap 才真正按 license 收口。
license 状态用 monkeypatch gate.get_license_state 直接注入,避免依赖磁盘密钥/真签名。
"""

from __future__ import annotations

import contextlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  注册主表(含 user_account,CapabilityStatus FK 需要)
from app.database import Base, get_db
from app.capability.models import CapabilityStatus  # noqa: F401  注册 capability_status
from app.capability import service as cap_service
from app.capability import entitlement as ent
from app.capability.decorators import require_capability
from app.capability.registry import Capability
from app.domains.license import gate
from app.domains.license.gate import LicenseState

PAID = Capability.FILL_SCHEDULED_DISPATCH   # 属 mod.task.pro
PAID2 = Capability.FIELD_SENSITIVITY        # 属 mod.masking
FREE = Capability.DATA_QUERY                # 免费档

ABSENT = LicenseState(present=False, status="active")
GRACE = LicenseState(present=True, status="grace")
EXPIRED = LicenseState(present=True, status="expired")
INVALID = LicenseState(present=True, status="invalid", reason="fingerprint")


def _active(*mods) -> LicenseState:
    return LicenseState(present=True, status="active", modules=set(mods))


def _db():
    # StaticPool + check_same_thread=False:TestClient 在别的线程跑路由也共享同一内存库
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


@contextlib.contextmanager
def _license(state: LicenseState, mode: str):
    orig = gate.get_license_state
    gate.get_license_state = lambda db: state
    ent.set_license_mode_override(mode)
    try:
        yield
    finally:
        gate.get_license_state = orig
        ent.set_license_mode_override(None)


# ─────────── 不变性:legacy_open + 无 license == 今天 ───────────

def test_legacy_open_no_license_is_identical_to_admin_toggle():
    db = _db()
    with _license(ABSENT, ent.LEGACY_OPEN):
        eff = ent.effective_status_map(db)
        admin = cap_service.status_map(db)
    assert eff == admin                      # 逐 cap 一致 → 存量零行为变化
    assert all(eff.values()) is True         # 默认全 default_enabled


# ─────────── freemium:免费 cap 开,付费 cap 收口 ───────────

def test_freemium_no_license_free_on_paid_off():
    db = _db()
    with _license(ABSENT, ent.FREEMIUM):
        eff = ent.effective_status_map(db)
    assert eff[FREE.value] is True
    assert eff[PAID.value] is False
    assert eff[PAID2.value] is False


# ─────────── active:按授权模块掩码 ───────────

def test_active_license_masks_by_module():
    db = _db()
    with _license(_active("mod.task.pro"), ent.FREEMIUM):
        eff = ent.effective_status_map(db)
        assert eff[PAID.value] is True       # mod.task.pro 已授权
        assert eff[PAID2.value] is False     # mod.masking 未授权
        assert eff[FREE.value] is True
    # active 路径与 mode 无关:legacy_open 下未授权模块同样收口
    with _license(_active("mod.task.pro"), ent.LEGACY_OPEN):
        assert ent.license_entitled(PAID2, db) is False


# ─────────── 交集:admin 关 压过 license 授权 ───────────

def test_admin_off_overrides_license_entitled():
    db = _db()
    cap_service.set_enabled(PAID, False, db)
    with _license(_active("mod.task.pro"), ent.FREEMIUM):
        assert ent.effective_is_enabled(PAID, db) is False
        assert ent.effective_status_map(db)[PAID.value] is False


# ─────────── grace 放行 / expired 收口 ───────────

def test_grace_allows_expired_blocks_paid_but_keeps_free():
    db = _db()
    with _license(GRACE, ent.FREEMIUM):
        assert ent.license_entitled(PAID, db) is True
        assert ent.license_entitled(PAID2, db) is True
    with _license(EXPIRED, ent.FREEMIUM):
        assert ent.license_entitled(PAID, db) is False
        assert ent.effective_status_map(db)[FREE.value] is True


# ─────────── invalid:按 mode 回退(IRON RULE,不反向多锁) ───────────

def test_invalid_follows_mode_not_a_lockout():
    db = _db()
    with _license(INVALID, ent.LEGACY_OPEN):
        assert ent.license_entitled(PAID, db) is True    # 失效=回退全开(==无 license)
    with _license(INVALID, ent.FREEMIUM):
        assert ent.license_entitled(PAID, db) is False   # 失效=回退免费档


# ─────────── 装饰器 402 / 403 / 200 区分 ───────────

def _client(db) -> TestClient:
    app = FastAPI()

    @app.get("/paid", dependencies=[require_capability(PAID)])
    def _paid():
        return {"ok": True}

    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def test_require_capability_402_403_200():
    db = _db()
    # admin 开 + freemium + 无 license → 402(付费墙)
    with _license(ABSENT, ent.FREEMIUM):
        assert _client(db).get("/paid").status_code == 402
    # admin 开 + 已授权模块 → 200
    with _license(_active("mod.task.pro"), ent.FREEMIUM):
        assert _client(db).get("/paid").status_code == 200
    # legacy_open + 无 license → 200(存量不受影响)
    with _license(ABSENT, ent.LEGACY_OPEN):
        assert _client(db).get("/paid").status_code == 200
    # admin 关 → 403(超管 kill-switch,压过一切)
    cap_service.set_enabled(PAID, False, db)
    with _license(_active("mod.task.pro"), ent.FREEMIUM):
        assert _client(db).get("/paid").status_code == 403


if __name__ == "__main__":
    test_legacy_open_no_license_is_identical_to_admin_toggle()
    test_freemium_no_license_free_on_paid_off()
    test_active_license_masks_by_module()
    test_admin_off_overrides_license_entitled()
    test_grace_allows_expired_blocks_paid_but_keeps_free()
    test_invalid_follows_mode_not_a_lockout()
    test_require_capability_402_403_200()
    print("ok")
