"""Notification channel config helpers for platform backup/restore."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any


SENSITIVE_NOTIFICATION_KEYS = {
    "webhook_url",
    "url",
    "secret",
    "smtp_password",
    "smtp_password_encrypted",
    "token",
    "access_token",
    "api_key",
    "key",
}


def _load_config(raw: str | dict | None) -> dict[str, Any]:
    if isinstance(raw, dict):
        return deepcopy(raw)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def dump_config(config: dict[str, Any]) -> str:
    return json.dumps(config, ensure_ascii=False)


def sanitize_notification_config(raw: str | dict | None) -> str:
    config = _load_config(raw)
    for key in list(config.keys()):
        if key.lower() in SENSITIVE_NOTIFICATION_KEYS and config.get(key):
            config[key] = "***"
    return dump_config(config)


def strip_sensitive_notification_config(raw: str | dict | None) -> str:
    config = _load_config(raw)
    for key in list(config.keys()):
        if key.lower() in SENSITIVE_NOTIFICATION_KEYS:
            config.pop(key, None)
    return dump_config(config)


def merge_notification_config(existing_raw: str | dict | None, incoming_raw: str | dict | None) -> str:
    existing = _load_config(existing_raw)
    incoming = _load_config(incoming_raw)
    merged = deepcopy(existing)
    for key, value in incoming.items():
        if key.lower() in SENSITIVE_NOTIFICATION_KEYS:
            continue
        merged[key] = value
    return dump_config(merged)
