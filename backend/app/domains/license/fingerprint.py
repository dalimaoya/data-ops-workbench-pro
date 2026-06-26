"""Stable, offline machine fingerprint for license binding.

Primary fingerprint = sha256(install_uuid), where install_uuid is a one-time UUID
persisted under DATA_DIR/license/install.uid. This is stable across reboots and,
crucially, survives a platform_backup restore of DATA_DIR — the硬 requirement for
air-gapped 政企 deployments. Pure stdlib; no network, no external commands.
"""

from __future__ import annotations

import hashlib
import os
import platform
import uuid

from app.database import DATA_DIR

_INSTALL_DIR = os.path.join(DATA_DIR, "license")
_INSTALL_UID_PATH = os.path.join(_INSTALL_DIR, "install.uid")


def ensure_install_uuid() -> tuple[str, bool]:
    """Return (uuid_hex, created). First call atomically writes the install uid file."""
    if os.path.exists(_INSTALL_UID_PATH):
        with open(_INSTALL_UID_PATH, "r", encoding="utf-8") as f:
            value = f.read().strip()
        if value:
            return value, False
    os.makedirs(_INSTALL_DIR, exist_ok=True)
    value = uuid.uuid4().hex
    tmp = _INSTALL_UID_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(value)
    os.replace(tmp, _INSTALL_UID_PATH)  # atomic
    return value, True


def get_install_uuid() -> str:
    return ensure_install_uuid()[0]


def compute_fingerprint() -> str:
    return hashlib.sha256(get_install_uuid().encode("utf-8")).hexdigest()


def fingerprint_match(bound_fp: str) -> bool:
    return bool(bound_fp) and compute_fingerprint() == bound_fp


def fingerprint_match_any(servers) -> bool:
    """多机/HA 集群授权:servers 列表中任一指纹与本机匹配即放行。"""
    if not servers:
        return False
    current = compute_fingerprint()
    return any(bool(s) and s == current for s in servers)


def describe_fingerprint() -> dict:
    return {
        "fingerprint": compute_fingerprint(),
        "install_uuid": get_install_uuid(),
        "algorithm": "sha256(install_uuid)",
        "hostname": platform.node(),
    }
