"""P6 Phase 4: 试用(TRIAL)机制 —— 通配机器码 + stage 透出。

试用证用 machine_fingerprint='*'(或 servers 含 '*')→ 在任意机器都激活(供随安装包
内置的试用证);stage=TRIAL 进入 LicenseState 供 UI 徽章/横幅。走 v2,stage 受签名保护。
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import set_public_key_override
from app.routers import license as lic_router

import license_tool as lt


class _User:
    username = "tester"


def _priv(pem: bytes):
    return load_pem_private_key(pem, password=None)


def _import(doc):
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    res = lic_router.import_license_doc(db, user=_User(), doc=doc)
    gate.clear_license_cache()
    return db, res


def _trial_spec(**over):
    s = {
        "license_no": "TRIAL-1", "machine_fingerprint": "*", "stage": "TRIAL",
        "modules": ["mod.ai.fill"], "feature_flags": {"concurrent": 50},
        "expires_at": "2099-01-01", "vendor": "SF1529", "client": "试用客户",
    }
    s.update(over)
    return s


def _with_temp_fp(fn):
    priv, pub = lt.generate_keypair()
    with tempfile.TemporaryDirectory() as tmp:
        od, op = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        set_public_key_override(pub)
        gate.clear_license_cache()
        try:
            fn(priv, pub)
        finally:
            set_public_key_override(None)
            gate.clear_license_cache()
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = od, op


def test_trial_wildcard_activates_on_any_machine_and_surfaces_stage():
    def body(priv, pub):
        # 本机真实指纹与 '*' 不同,但通配证仍应 active
        doc = lt.issue(_trial_spec(), _priv(priv), v2=True)
        db, res = _import(doc)
        assert res["fingerprint_match"] is True
        st = gate.get_license_state(db)
        assert st.status == "active"
        assert st.stage == "TRIAL"
        assert st.modules == {"mod.ai.fill"}
    _with_temp_fp(body)


def test_trial_wildcard_via_servers_list():
    def body(priv, pub):
        doc = lt.issue(_trial_spec(license_no="T-SRV", machine_fingerprint=None, servers=["*"]),
                       _priv(priv), v2=True)
        db, res = _import(doc)
        assert res["fingerprint_match"] is True
        assert gate.get_license_state(db).status == "active"
    _with_temp_fp(body)


def test_trial_expired_degrades():
    def body(priv, pub):
        doc = lt.issue(_trial_spec(license_no="T-EXP", expires_at="2020-01-01", grace_days=1),
                       _priv(priv), v2=True)
        db, _ = _import(doc)
        st = gate.get_license_state(db)
        assert st.status == "expired"
        assert st.stage == "TRIAL"  # stage 即使过期仍可读(供 UI 文案)
    _with_temp_fp(body)


def test_formal_license_still_binds_to_machine():
    # 非通配(FORMAL)仍严格绑定:别的机器指纹 → invalid
    def body(priv, pub):
        doc = lt.issue(_trial_spec(license_no="FORMAL-X", machine_fingerprint="someone-else-fp",
                                   stage="FORMAL"), _priv(priv), v2=True)
        db, _ = _import(doc)
        st = gate.get_license_state(db)
        assert st.status == "invalid" and st.reason == "fingerprint"
    _with_temp_fp(body)


if __name__ == "__main__":
    test_trial_wildcard_activates_on_any_machine_and_surfaces_stage()
    test_trial_wildcard_via_servers_list()
    test_trial_expired_degrades()
    test_formal_license_still_binds_to_machine()
    print("ok")
