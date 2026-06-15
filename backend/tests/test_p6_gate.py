"""P6 S4-S5: license gate state machine, capacity, plugin gating, plugin_guard no-regression."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import LicenseGrant, UserAccount, _now_bjt
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import set_public_key_override, sign_canonical

_PRIV = Ed25519PrivateKey.generate()
_PUB = _PRIV.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _add_users(db, n):
    for i in range(n):
        db.add(UserAccount(username=f"u{i}", password_hash="x", role="operator", status="enabled"))
    db.commit()


def _install_license(db, *, modules, plugin_keys, max_users=None, expires_at=None, grace_days=7,
                     fp_value=None, tamper=False):
    body = {
        "license_no": "LIC", "product": "data-ops-workbench",
        "machine_fingerprint": fp_value if fp_value is not None else fp.compute_fingerprint(),
        "max_projects": None, "max_users": max_users, "modules": modules, "plugin_keys": plugin_keys,
        "feature_flags": {}, "issued_at": "2026-06-01T00:00:00",
        "expires_at": expires_at.isoformat() if expires_at else None, "grace_days": grace_days,
    }
    sig = sign_canonical(body, _PRIV)
    if tamper:
        body["max_users"] = (max_users or 0) + 999  # invalidate signature
    db.add(LicenseGrant(
        license_no="LIC", product="data-ops-workbench", fingerprint=body["machine_fingerprint"],
        max_projects=None, max_users=max_users, modules_json=json.dumps(modules),
        plugin_keys=json.dumps(plugin_keys), feature_flags_json="{}", issued_at=_now_bjt(),
        expires_at=expires_at, grace_days=grace_days, signature=sig,
        raw_payload_json=json.dumps(body),
    ))
    db.commit()
    gate.clear_license_cache()


def test_absent_license_is_noop():
    db = _session()
    gate.clear_license_cache()
    try:
        st = gate.get_license_state(db)
        assert st.present is False
        gate.enforce_module(db, "manage")        # no raise
        gate.enforce_capacity(db, "users")       # no raise
        assert gate.gate_plugin("x", True, db) is True
        assert gate.gate_plugin("x", False, db) is False
    finally:
        db.close()


def test_active_module_plugin_and_capacity():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        try:
            _add_users(db, 2)
            _install_license(db, modules=["manage"], plugin_keys=["p1"], max_users=2)
            st = gate.get_license_state(db)
            assert st.present and st.status == "active"
            gate.enforce_module(db, "manage")                       # granted
            with pytest.raises(HTTPException):
                gate.enforce_module(db, "ops")                      # not granted -> 402
            assert gate.gate_plugin("p1", True, db) is True
            assert gate.gate_plugin("p2", True, db) is False        # tightened
            assert gate.gate_plugin("p1", False, db) is False       # never widened
            with pytest.raises(HTTPException):
                gate.enforce_capacity(db, "users")                  # 2 >= limit 2
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_invalid_and_fingerprint_mismatch_are_noop():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        db = _session()
        try:
            # tampered signature
            _install_license(db, modules=["manage"], plugin_keys=["p1"], tamper=True)
            assert gate.get_license_state(db).status == "invalid"
            gate.enforce_module(db, "ops")                          # no raise (no-op)
            assert gate.gate_plugin("p2", True, db) is True         # passthrough base

            # fingerprint mismatch
            db.query(LicenseGrant).delete(); db.commit(); gate.clear_license_cache()
            _install_license(db, modules=["manage"], plugin_keys=["p1"], fp_value="deadbeef")
            assert gate.get_license_state(db).status == "invalid"
            gate.enforce_module(db, "ops")                          # no raise
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_grace_and_expired():
    with tempfile.TemporaryDirectory() as tmp:
        fp._INSTALL_DIR, fp._INSTALL_UID_PATH = tmp, os.path.join(tmp, "install.uid")
        set_public_key_override(_PUB)
        now = _now_bjt().replace(tzinfo=None)
        db = _session()
        try:
            # expired 2 days ago, grace 7 -> grace: module reads OK, capacity blocked
            _install_license(db, modules=["manage"], plugin_keys=["p1"], max_users=99,
                             expires_at=now - timedelta(days=2), grace_days=7)
            assert gate.get_license_state(db).status == "grace"
            gate.enforce_module(db, "ops")                          # grace lets reads continue
            with pytest.raises(HTTPException):
                gate.enforce_capacity(db, "users")                 # new blocked in grace

            # expired beyond grace -> module 402
            db.query(LicenseGrant).delete(); db.commit(); gate.clear_license_cache()
            _install_license(db, modules=["manage"], plugin_keys=["p1"],
                             expires_at=now - timedelta(days=10), grace_days=7)
            assert gate.get_license_state(db).status == "expired"
            with pytest.raises(HTTPException):
                gate.enforce_module(db, "manage")
        finally:
            db.close()
            set_public_key_override(None)
            gate.clear_license_cache()


def test_plugin_guard_no_regression_without_license():
    from app.utils.plugin_guard import is_plugin_authorized_for_user
    db = _session()
    gate.clear_license_cache()
    try:
        superadmin = UserAccount(id=1, username="root", password_hash="x", role="superadmin", status="enabled")
        db.add(superadmin)
        db.commit()
        # no license -> behaves exactly like baseline (superadmin authorized)
        assert is_plugin_authorized_for_user("plugin-x", superadmin, db) is True
    finally:
        db.close()


if __name__ == "__main__":
    test_absent_license_is_noop()
    test_plugin_guard_no_regression_without_license()
    print("ok (run via pytest for HTTPException cases)")
