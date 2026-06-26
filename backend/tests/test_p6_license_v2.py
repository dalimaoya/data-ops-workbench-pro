"""P6 Phase 1.5: v2 整 body 全签 + Sefonsoft 多产品/多机对齐。

关键安全断言:v2 下**嵌套 metadata/servers/products 字段被签名覆盖**,篡改即验签失败
(v1 的 11 字段白名单覆盖不到嵌套,是篡改面;v2 堵上)。并验证向后兼容与防降级。
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from cryptography.hazmat.primitives.serialization import load_pem_private_key

import app.models  # noqa: F401
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import set_public_key_override, verify_license_signature, _is_v2
from app.routers import license as lic_router

import license_tool as lt


class _User:
    username = "tester"


def _priv(pem: bytes):
    return load_pem_private_key(pem, password=None)


def _spec(**over) -> dict:
    s = {
        "license_no": "V2-1", "machine_fingerprint": "deadbeef",
        "max_projects": 50, "max_users": 500,
        "modules": ["mod.approval.pro", "mod.ai.fill"], "plugin_keys": ["plugin-x"],
        "feature_flags": {"concurrent": 200}, "expires_at": "2099-01-01", "grace_days": 15,
        "vendor": "SF1529", "client": "某局", "stage": "FORMAL", "product_code": "DOWB_PRO",
    }
    s.update(over)
    return s


# ── 1) v2 整 body 全签:嵌套字段被保护,篡改即失败 ──

def test_v2_whole_body_signed_detects_nested_tamper():
    priv, pub = lt.generate_keypair()
    set_public_key_override(pub)
    try:
        doc = lt.issue(_spec(), _priv(priv), v2=True)
        assert _is_v2(doc["body"]) is True
        assert verify_license_signature(doc["body"], doc["signature"]) is True

        # 篡改嵌套 products 限额 → 失败(v1 白名单覆盖不到这里,v2 能抓)
        t1 = {**doc["body"]}
        t1["products"] = [{**doc["body"]["products"][0], "properties": {"max_users": 999999}}]
        assert verify_license_signature(t1, doc["signature"]) is False

        # 篡改嵌套 metadata.vendor → 失败
        t2 = {**doc["body"], "metadata": {**doc["body"]["metadata"], "vendor": "EVIL"}}
        assert verify_license_signature(t2, doc["signature"]) is False

        # 篡改 servers(加一台机器)→ 失败
        t3 = {**doc["body"], "servers": doc["body"]["servers"] + ["attacker-fp"]}
        assert verify_license_signature(t3, doc["signature"]) is False
    finally:
        set_public_key_override(None)


# ── 2) 防降级:删 schema 退回 legacy 口径 → 验签失败 ──

def test_v2_downgrade_strip_schema_fails():
    priv, pub = lt.generate_keypair()
    set_public_key_override(pub)
    try:
        doc = lt.issue(_spec(), _priv(priv), v2=True)
        stripped = {k: v for k, v in doc["body"].items() if k != "schema"}
        assert verify_license_signature(stripped, doc["signature"]) is False
    finally:
        set_public_key_override(None)


# ── 3) 向后兼容:v1(无 schema)仍验过 ──

def test_v1_legacy_still_verifies():
    priv, pub = lt.generate_keypair()
    set_public_key_override(pub)
    try:
        doc = lt.issue(_spec(), _priv(priv), v2=False)
        assert _is_v2(doc["body"]) is False
        assert "schema" not in doc["body"]
        assert verify_license_signature(doc["body"], doc["signature"]) is True
    finally:
        set_public_key_override(None)


# ── 4) v2 多机:任一 server 匹配本机即 active;都不匹配 → invalid/fingerprint ──

def test_v2_multi_server_binding():
    priv, pub = lt.generate_keypair()
    with tempfile.TemporaryDirectory() as tmp:
        od, op = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        set_public_key_override(pub)
        gate.clear_license_cache()
        try:
            this_fp = fp.compute_fingerprint()

            # 本机在 servers 列表里 → active
            doc = lt.issue(_spec(license_no="MS-OK", servers=[this_fp, "node-b-fp"],
                                 machine_fingerprint=None), _priv(priv), v2=True)
            from sqlalchemy import create_engine
            from sqlalchemy.orm import sessionmaker
            from app.database import Base
            eng = create_engine("sqlite://"); Base.metadata.create_all(eng)
            db = sessionmaker(bind=eng)()
            res = lic_router.import_license_doc(db, user=_User(), doc=doc)
            gate.clear_license_cache()
            assert res["fingerprint_match"] is True
            assert gate.get_license_state(db).status == "active"

            # 本机不在 servers → invalid/fingerprint
            doc2 = lt.issue(_spec(license_no="MS-NO", servers=["node-a-fp", "node-b-fp"],
                                  machine_fingerprint=None), _priv(priv), v2=True)
            eng2 = create_engine("sqlite://"); Base.metadata.create_all(eng2)
            db2 = sessionmaker(bind=eng2)()
            lic_router.import_license_doc(db2, user=_User(), doc=doc2)
            gate.clear_license_cache()
            st2 = gate.get_license_state(db2)
            assert st2.status == "invalid" and st2.reason == "fingerprint"
        finally:
            set_public_key_override(None)
            gate.clear_license_cache()
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = od, op


# ── 5) v2 端到端:铸证 → 真 import → gate active,平铺字段仍被 gate 正确读取 ──

def test_v2_end_to_end_active_and_flat_fields_read():
    priv, pub = lt.generate_keypair()
    with tempfile.TemporaryDirectory() as tmp:
        od, op = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        set_public_key_override(pub)
        gate.clear_license_cache()
        try:
            from sqlalchemy import create_engine
            from sqlalchemy.orm import sessionmaker
            from app.database import Base
            this_fp = fp.compute_fingerprint()
            doc = lt.issue(_spec(machine_fingerprint=this_fp), _priv(priv), v2=True)
            eng = create_engine("sqlite://"); Base.metadata.create_all(eng)
            db = sessionmaker(bind=eng)()
            lic_router.import_license_doc(db, user=_User(), doc=doc)
            gate.clear_license_cache()
            st = gate.get_license_state(db)
            assert st.status == "active"
            assert st.modules == {"mod.approval.pro", "mod.ai.fill"}
            assert st.max_users == 500
            assert st.feature_flags == {"concurrent": 200}
        finally:
            set_public_key_override(None)
            gate.clear_license_cache()
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = od, op


if __name__ == "__main__":
    test_v2_whole_body_signed_detects_nested_tamper()
    test_v2_downgrade_strip_schema_fails()
    test_v1_legacy_still_verifies()
    test_v2_multi_server_binding()
    test_v2_end_to_end_active_and_flat_fields_read()
    print("ok")
