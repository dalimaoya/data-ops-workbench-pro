"""P6 S6: license import (verify/persist) + status payload."""

from __future__ import annotations

import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import LicenseGrant
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import set_public_key_override, sign_canonical
from app.routers.license import _status_payload, import_license_doc

_PRIV = Ed25519PrivateKey.generate()
_PUB = _PRIV.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
_ADMIN = SimpleNamespace(username="admin", role="superadmin")


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _doc(*, fp_value=None, product="data-ops-workbench", license_no="LIC1", tamper=False, **over):
    body = {
        "license_no": license_no, "product": product,
        "machine_fingerprint": fp_value if fp_value is not None else fp.compute_fingerprint(),
        "max_projects": 5, "max_users": 20, "modules": ["manage"], "plugin_keys": ["plugin-x"],
        "feature_flags": {"sheet_fill": True}, "issued_at": "2026-06-01T00:00:00",
        "expires_at": None, "grace_days": 7,
    }
    body.update(over)
    sig = sign_canonical(body, _PRIV)
    if tamper:
        body["max_users"] = 9999
    return {"body": body, "signature": sig}


def test_import_valid_then_status():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        gate.clear_license_cache()
        try:
            empty = _status_payload(db)
            assert empty["state"] == "none" and empty["quota"]["users"]["limit"] is None

            res = import_license_doc(db, user=_ADMIN, doc=_doc())
            assert res["success"] and res["state"] == "active" and res["fingerprint_match"] is True
            st = _status_payload(db)
            assert st["state"] == "active" and st["modules"] == ["manage"]
            assert st["quota"]["users"]["limit"] == 20 and st["fingerprint_match"] is True
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_import_tampered_and_wrong_product_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        gate.clear_license_cache()
        try:
            with pytest.raises(HTTPException) as e1:
                import_license_doc(db, user=_ADMIN, doc=_doc(tamper=True))
            assert e1.value.status_code == 400
            db.rollback()
            assert db.query(LicenseGrant).count() == 0  # not persisted

            with pytest.raises(HTTPException) as e2:
                import_license_doc(db, user=_ADMIN, doc=_doc(product="other"))
            assert e2.value.status_code == 400
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_import_fingerprint_mismatch_persists_invalid():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        gate.clear_license_cache()
        try:
            res = import_license_doc(db, user=_ADMIN, doc=_doc(fp_value="deadbeef"))
            assert res["state"] == "invalid" and res["fingerprint_match"] is False
            assert db.query(LicenseGrant).filter(LicenseGrant.is_deleted == 0).count() == 1  # persisted
            st = _status_payload(db)
            assert st["state"] == "invalid" and st["fingerprint_match"] is False
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_reimport_supersedes_without_duplicates():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        gate.clear_license_cache()
        try:
            import_license_doc(db, user=_ADMIN, doc=_doc(license_no="LIC1", max_users=20))
            import_license_doc(db, user=_ADMIN, doc=_doc(license_no="LIC1", max_users=30))  # reimport same no
            import_license_doc(db, user=_ADMIN, doc=_doc(license_no="LIC2", max_users=40))  # new supersedes
            active = db.query(LicenseGrant).filter(LicenseGrant.is_deleted == 0).all()
            assert len(active) == 1 and active[0].license_no == "LIC2" and active[0].max_users == 40
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


if __name__ == "__main__":
    test_import_valid_then_status()
    test_import_fingerprint_mismatch_persists_invalid()
    test_reimport_supersedes_without_duplicates()
    print("ok (run via pytest for HTTPException cases)")
