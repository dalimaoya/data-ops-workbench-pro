"""Offline Ed25519 verification for license files (mirrors activation code verify).

A license file is JSON: {"body": {...signed fields...}, "signature": "<base64>"}.
The signature covers a canonical serialization of the body's signed fields.
Offline only — no network. Public key is a local PEM (license_public.pem, falling
back to activation_public.pem so dev / existing activation-code deployments work).
"""

from __future__ import annotations

import base64
import json
import os
from typing import Optional

from app.database import DATA_DIR

PRODUCT = "data-ops-workbench"
LICENSE_PUBLIC_KEY_PATH = os.path.join(DATA_DIR, "license_public.pem")
_ACTIVATION_PUBLIC_KEY_PATH = os.path.join(DATA_DIR, "activation_public.pem")

# v2 schema 前缀:整 body 全签(见 canonical_bytes)。
SCHEMA_V2_PREFIX = "datalink-license/2"

# v1(legacy)签名字段白名单;canonical form sorts keys(含嵌套)。
# v2 改为「整 body 减 signature 全签」,堵住嵌套(metadata/servers/products)字段的篡改面。
_SIGNED_FIELDS = [
    "license_no", "product", "machine_fingerprint", "max_projects", "max_users",
    "modules", "plugin_keys", "feature_flags", "issued_at", "expires_at", "grace_days",
]


def _is_v2(body: dict) -> bool:
    return str(body.get("schema") or "").startswith(SCHEMA_V2_PREFIX)

# Test hook: inject a public key PEM without touching DATA_DIR.
_override_public_key: Optional[bytes] = None


def set_public_key_override(pem: Optional[bytes]) -> None:
    global _override_public_key
    _override_public_key = pem


def _load_license_public_key() -> Optional[bytes]:
    if _override_public_key is not None:
        return _override_public_key
    for path in (LICENSE_PUBLIC_KEY_PATH, _ACTIVATION_PUBLIC_KEY_PATH):
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read()
    return None


def canonical_bytes(body: dict) -> bytes:
    """Deterministic bytes signed/verified. sort_keys=True normalizes nested dicts too.

    v2(schema 以 datalink-license/2 开头):对**整个 body 减去 signature** 全签,
    嵌套 metadata/servers/products 全部进入签名,杜绝夹带未签名字段。
    v1(legacy / 无 schema):仍按 11 字段白名单,保证旧证书继续验过。
    下游 downgrade 攻击(删 schema 退回 legacy)会因签名口径不符而验签失败,故安全。
    """
    if _is_v2(body):
        canon = {k: v for k, v in body.items() if k != "signature"}
    else:
        canon = {k: body.get(k) for k in _SIGNED_FIELDS}
    return json.dumps(canon, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def sign_canonical(body: dict, private_key) -> str:
    """Sign a body with an Ed25519 private key -> base64 signature (used by the dev/gen tool + tests)."""
    return base64.b64encode(private_key.sign(canonical_bytes(body))).decode("ascii")


def verify_license_signature(body: dict, signature_b64: Optional[str], *, public_key_pem: Optional[bytes] = None) -> bool:
    pem = public_key_pem if public_key_pem is not None else _load_license_public_key()
    if not pem or not signature_b64:
        return False
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import load_pem_public_key

        public_key = load_pem_public_key(pem)
        if not isinstance(public_key, Ed25519PublicKey):
            return False
        public_key.verify(base64.b64decode(signature_b64), canonical_bytes(body))
        return True
    except Exception:
        return False
