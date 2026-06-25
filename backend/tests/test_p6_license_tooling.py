"""P6 Phase 0: 发证工具链 (license_tool.py) — keygen / issue / verify 端到端。

核心断言:本工具铸出的 license **落库后被真正的 gate 评估为 active**,
即「发证 → 导入 → 验签 → 门禁生效」整条链路打通(此前 /import 因无公钥恒 400)。
全程用 set_public_key_override 注入内存公钥,gate 无需磁盘 .pem,契合自评 gate 的离线要求。
"""

from __future__ import annotations

import datetime
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import (
    PRODUCT,
    _SIGNED_FIELDS,
    set_public_key_override,
    verify_license_signature,
)
from app.routers import license as lic_router

import license_tool as lt


class _User:
    username = "tester"


def _priv_obj(priv_pem: bytes):
    return load_pem_private_key(priv_pem, password=None)


def _spec(**over) -> dict:
    s = {
        "license_no": "TOOL-1",
        "machine_fingerprint": "deadbeef",
        "max_projects": 50,
        "max_users": 500,
        "modules": ["mod.approval.pro", "mod.ai.fill"],
        "plugin_keys": ["plugin-x"],
        "feature_flags": {"concurrent": 200},
        "expires_at": None,
        "grace_days": 15,
    }
    s.update(over)
    return s


def _fresh_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _import(doc: dict):
    """走**真正的生产导入路径** import_license_doc(而非复刻其映射),
    确保绿测真的覆盖落库口径。返回 (db, import_result)。"""
    db = _fresh_db()
    res = lic_router.import_license_doc(db, user=_User(), doc=doc)
    gate.clear_license_cache()
    return db, res


def _days_ago_iso(n: int) -> str:
    return (gate._now() - datetime.timedelta(days=n)).date().isoformat()


# ─────────────── 1) 签名往返 / 篡改 / 错钥 ───────────────

def test_keygen_issue_verify_roundtrip_tamper_wrong_key():
    priv_pem, pub_pem = lt.generate_keypair()
    set_public_key_override(pub_pem)
    try:
        doc = lt.issue(_spec(), _priv_obj(priv_pem))
        assert verify_license_signature(doc["body"], doc["signature"]) is True

        # 篡改任一签名字段 -> 失败
        tampered = dict(doc["body"], max_users=999999)
        assert verify_license_signature(tampered, doc["signature"]) is False

        # 换一把公钥 -> 失败
        _, pub2 = lt.generate_keypair()
        set_public_key_override(pub2)
        assert verify_license_signature(doc["body"], doc["signature"]) is False
    finally:
        set_public_key_override(None)


# ─────────────── 2) build_body 只产出签名字段、产品码钉死 ───────────────

def test_build_body_only_signed_fields_and_product_pinned():
    body = lt.build_body(_spec(product="someone-tried-to-override"))
    assert set(body.keys()) == set(_SIGNED_FIELDS)
    assert body["product"] == PRODUCT  # 始终钉死本产品,无法被 spec 覆盖
    # 加密口令加密私钥也能正常加载并签名
    priv_pem, pub_pem = lt.generate_keypair(password="s3cret")
    set_public_key_override(pub_pem)
    try:
        key = load_pem_private_key(priv_pem, password=b"s3cret")
        doc = lt.issue(_spec(), key)
        assert verify_license_signature(doc["body"], doc["signature"]) is True
    finally:
        set_public_key_override(None)


# ─────────────── 2b) 坏到期日硬失败(不得静默铸成永久授权)───────────────

def test_malformed_expires_is_rejected_not_silently_perpetual():
    # 引擎 _parse_dt 会吞掉坏日期 -> None(永久);工具必须在签名前拦下
    with pytest.raises(SystemExit):
        lt.build_body(_spec(expires_at="2027/06/30"))
    # 合法的 date-only 与留空(永久)都应通过
    assert lt.build_body(_spec(expires_at="2027-06-30"))["expires_at"] == "2027-06-30"
    assert lt.build_body(_spec(expires_at=None))["expires_at"] is None


# ─────────────── 3) XML 外观件嵌入同一签名、含模块/属性 ───────────────

def test_xml_facade_embeds_same_signature():
    priv_pem, pub_pem = lt.generate_keypair()
    doc = lt.issue(_spec(), _priv_obj(priv_pem))
    xml = lt.to_xml(doc, {"vendor": "SF1529", "client": "X<&>局", "stage": "FORMAL"})
    assert doc["signature"] in xml          # 同一把签名
    assert "mod.approval.pro" in xml        # 模块进 XML
    assert 'name="concurrent"' in xml       # feature_flag 进 Properties
    assert "X&lt;&amp;&gt;局" in xml         # XML 转义正确(防注入/坏 XML)


# ─────────────── 4) 端到端:铸出的证书经**真 import** 后 gate 判 active ───────────────

def test_minted_license_evaluates_active_in_gate():
    priv_pem, pub_pem = lt.generate_keypair()
    with tempfile.TemporaryDirectory() as tmp:
        od, op = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        set_public_key_override(pub_pem)
        gate.clear_license_cache()
        try:
            this_fp = fp.compute_fingerprint()
            doc = lt.issue(_spec(machine_fingerprint=this_fp, expires_at="2099-01-01"), _priv_obj(priv_pem))
            db, res = _import(doc)
            assert res["success"] is True and res["state"] == "active" and res["fingerprint_match"] is True

            st = gate.get_license_state(db)
            assert st.present is True
            assert st.status == "active"
            assert st.reason is None
            assert st.modules == {"mod.approval.pro", "mod.ai.fill"}
            assert st.max_users == 500
            assert st.feature_flags == {"concurrent": 200}
        finally:
            set_public_key_override(None)
            gate.clear_license_cache()
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = od, op


# ─────────────── 5) 端到端:过期 / 宽限 / 指纹不符 各自的终态(真 import) ───────────────

def test_minted_license_expired_grace_and_fingerprint_mismatch():
    priv_pem, pub_pem = lt.generate_keypair()
    with tempfile.TemporaryDirectory() as tmp:
        od, op = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        set_public_key_override(pub_pem)
        gate.clear_license_cache()
        try:
            this_fp = fp.compute_fingerprint()

            # 10 天前过期、宽限 7 天 -> 已超出宽限 -> expired(诚实窗口,不依赖 grace=0)
            doc = lt.issue(_spec(license_no="EXP", machine_fingerprint=this_fp,
                                 expires_at=_days_ago_iso(10), grace_days=7), _priv_obj(priv_pem))
            db, _ = _import(doc)
            assert gate.get_license_state(db).status == "expired"

            # 2 天前过期、宽限 30 天 -> 仍在宽限 -> grace
            doc2 = lt.issue(_spec(license_no="GRC", machine_fingerprint=this_fp,
                                  expires_at=_days_ago_iso(2), grace_days=30), _priv_obj(priv_pem))
            db2, _ = _import(doc2)
            assert gate.get_license_state(db2).status == "grace"

            # 机器码不符 -> invalid(reason=fingerprint),按 IRON RULE 后续门禁 no-op
            doc3 = lt.issue(_spec(license_no="FPX", machine_fingerprint="deadbeef",
                                  expires_at="2099-01-01"), _priv_obj(priv_pem))
            db3, res3 = _import(doc3)
            assert res3["fingerprint_match"] is False
            st3 = gate.get_license_state(db3)
            assert st3.status == "invalid" and st3.reason == "fingerprint"
        finally:
            set_public_key_override(None)
            gate.clear_license_cache()
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = od, op


if __name__ == "__main__":
    test_keygen_issue_verify_roundtrip_tamper_wrong_key()
    test_build_body_only_signed_fields_and_product_pinned()
    test_malformed_expires_is_rejected_not_silently_perpetual()
    test_xml_facade_embeds_same_signature()
    test_minted_license_evaluates_active_in_gate()
    test_minted_license_expired_grace_and_fingerprint_mismatch()
    print("ok")
