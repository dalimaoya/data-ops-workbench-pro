"""P6 S1-S3: LicenseGrant model, Ed25519 sign/verify (tamper/wrong-key), fingerprint."""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import LicenseGrant, _now_bjt
from app.domains.license import fingerprint as fp
from app.domains.license.verify import set_public_key_override, sign_canonical, verify_license_signature


def _keypair():
    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return priv, pub_pem


def _body(**over):
    b = {
        "license_no": "LIC1", "product": "data-ops-workbench", "machine_fingerprint": "fp",
        "max_projects": 10, "max_users": 50, "modules": ["manage"], "plugin_keys": ["plugin-x"],
        "feature_flags": {"sheet_fill": True, "multi_row": False},
        "issued_at": "2026-06-01T00:00:00", "expires_at": None, "grace_days": 7,
    }
    b.update(over)
    return b


def test_sign_verify_roundtrip_tamper_and_wrong_key():
    priv, pub = _keypair()
    set_public_key_override(pub)
    try:
        body = _body()
        sig = sign_canonical(body, priv)
        assert verify_license_signature(body, sig) is True

        # feature_flags key order must not matter (canonical sorts keys)
        reordered = _body(feature_flags={"multi_row": False, "sheet_fill": True})
        assert verify_license_signature(reordered, sig) is True

        # tampering any signed field invalidates
        assert verify_license_signature(_body(max_users=9999), sig) is False
        # missing signature
        assert verify_license_signature(body, None) is False
        # wrong key
        _, pub2 = _keypair()
        set_public_key_override(pub2)
        assert verify_license_signature(body, sig) is False
    finally:
        set_public_key_override(None)


def test_license_grant_unique_license_no():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        db.add(LicenseGrant(license_no="L1", product="data-ops-workbench", fingerprint="f",
                            modules_json="[]", plugin_keys="[]", feature_flags_json="{}",
                            issued_at=_now_bjt(), signature="s", raw_payload_json="{}"))
        db.commit()
        db.add(LicenseGrant(license_no="L1", product="data-ops-workbench", fingerprint="f",
                            modules_json="[]", plugin_keys="[]", feature_flags_json="{}",
                            issued_at=_now_bjt(), signature="s2", raw_payload_json="{}"))
        with pytest.raises(IntegrityError):
            db.commit()
    finally:
        db.close()


def test_fingerprint_stable_and_backup_restorable():
    with tempfile.TemporaryDirectory() as tmp:
        orig_dir, orig_path = fp._INSTALL_DIR, fp._INSTALL_UID_PATH
        fp._INSTALL_DIR = tmp
        fp._INSTALL_UID_PATH = os.path.join(tmp, "install.uid")
        try:
            uid, created = fp.ensure_install_uuid()
            assert created is True
            uid2, created2 = fp.ensure_install_uuid()
            assert created2 is False and uid2 == uid          # stable
            f1 = fp.compute_fingerprint()
            assert fp.compute_fingerprint() == f1             # deterministic
            assert fp.fingerprint_match(f1) is True
            assert fp.fingerprint_match("deadbeef") is False
            # losing install.uid (no backup) changes the fingerprint
            os.remove(fp._INSTALL_UID_PATH)
            assert fp.compute_fingerprint() != f1
        finally:
            fp._INSTALL_DIR, fp._INSTALL_UID_PATH = orig_dir, orig_path


if __name__ == "__main__":
    test_sign_verify_roundtrip_tamper_and_wrong_key()
    test_fingerprint_stable_and_backup_restorable()
    print("ok (run via pytest for IntegrityError case)")
