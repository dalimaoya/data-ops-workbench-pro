"""AI config backup/restore helpers."""

from __future__ import annotations

from app.models import AIConfig


AI_CONFIG_FIELDS = (
    "id",
    "ai_enabled",
    "engine_mode",
    "platform_name",
    "api_protocol",
    "api_url",
    "model_name",
    "max_tokens",
    "temperature",
    "local_api_protocol",
    "local_api_url",
    "local_model_name",
    "local_max_tokens",
    "local_temperature",
    "cloud_platform_name",
    "cloud_api_protocol",
    "cloud_api_url",
    "cloud_model_name",
    "cloud_max_tokens",
    "cloud_temperature",
    "feature_flags",
)


SENSITIVE_AI_CONFIG_FIELDS = (
    "api_key_encrypted",
    "local_api_key_encrypted",
    "cloud_api_key_encrypted",
)


def serialize_ai_config(row: AIConfig) -> dict:
    data = {field: getattr(row, field, None) for field in AI_CONFIG_FIELDS}
    for field in SENSITIVE_AI_CONFIG_FIELDS:
        data[field] = "***"
    return data


def ai_config_restore_kwargs(
    data: dict,
    updated_by: str = "restore",
    clear_sensitive: bool = True,
) -> dict:
    kwargs = {field: data.get(field) for field in AI_CONFIG_FIELDS if field != "id"}
    if clear_sensitive:
        for field in SENSITIVE_AI_CONFIG_FIELDS:
            kwargs[field] = ""
    kwargs["ai_enabled"] = data.get("ai_enabled", 1)
    kwargs["engine_mode"] = data.get("engine_mode") or "builtin"
    kwargs["api_protocol"] = data.get("api_protocol") or "openai"
    kwargs["max_tokens"] = data.get("max_tokens") or 4096
    kwargs["temperature"] = data.get("temperature") if data.get("temperature") is not None else 0.3
    kwargs["local_api_protocol"] = data.get("local_api_protocol") or "openai"
    kwargs["local_max_tokens"] = data.get("local_max_tokens") or 4096
    kwargs["local_temperature"] = data.get("local_temperature") if data.get("local_temperature") is not None else 0.3
    kwargs["cloud_api_protocol"] = data.get("cloud_api_protocol") or "openai"
    kwargs["cloud_max_tokens"] = data.get("cloud_max_tokens") or 4096
    kwargs["cloud_temperature"] = data.get("cloud_temperature") if data.get("cloud_temperature") is not None else 0.3
    kwargs["updated_by"] = updated_by
    return kwargs


def apply_ai_config_backup(
    row: AIConfig,
    data: dict,
    updated_by: str = "restore",
    clear_sensitive: bool = True,
) -> None:
    for field, value in ai_config_restore_kwargs(
        data,
        updated_by=updated_by,
        clear_sensitive=clear_sensitive,
    ).items():
        setattr(row, field, value)
