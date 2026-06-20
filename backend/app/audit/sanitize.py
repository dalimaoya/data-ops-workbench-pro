"""请求参数脱敏(password / token / captcha 等 → "***")。吸收自 smart-data-platform。"""
from __future__ import annotations

from typing import Any

_SENSITIVE_KEYS = {
    "password",
    "password_enc",
    "password_encrypted",
    "token",
    "new_password",
    "old_password",
    "captcha_code",
    "captcha",
    "jwt",
    "secret",
    "access_token",
    "refresh_token",
}


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("***" if isinstance(k, str) and k.lower() in _SENSITIVE_KEYS else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(_redact(item) for item in obj)
    return obj


def sanitize_params(obj: Any) -> Any:
    """递归把敏感 key 的值替换为 "***",保持同形状。"""
    return _redact(obj)
