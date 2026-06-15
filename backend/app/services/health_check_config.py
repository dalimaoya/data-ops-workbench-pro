"""Configuration service for datasource health checks."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import HealthCheckConfig


def get_health_check_config(db: Session, *, operator_user: str) -> dict:
    config = _get_or_create_config(db, operator_user=operator_user)
    return _config_to_response(config)


def update_health_check_config(db: Session, *, body, operator_user: str) -> dict:
    config = _get_or_create_config(db, operator_user=operator_user, flush_only=True)
    if body.check_interval_minutes is not None:
        config.check_interval_minutes = body.check_interval_minutes
    if body.auto_check_enabled is not None:
        config.auto_check_enabled = 1 if body.auto_check_enabled else 0
    if body.notify_on_error is not None:
        config.notify_on_error = 1 if body.notify_on_error else 0
    if body.slow_threshold_ms is not None:
        config.slow_threshold_ms = body.slow_threshold_ms

    config.updated_by = operator_user
    db.commit()
    return {"message": "巡检配置已更新"}


def _get_or_create_config(db: Session, *, operator_user: str, flush_only: bool = False) -> HealthCheckConfig:
    config = db.query(HealthCheckConfig).first()
    if config:
        return config

    config = HealthCheckConfig(updated_by=operator_user)
    db.add(config)
    if flush_only:
        db.flush()
    else:
        db.commit()
        db.refresh(config)
    return config


def _config_to_response(config: HealthCheckConfig) -> dict:
    return {
        "check_interval_minutes": config.check_interval_minutes,
        "auto_check_enabled": bool(config.auto_check_enabled),
        "notify_on_error": bool(config.notify_on_error),
        "slow_threshold_ms": config.slow_threshold_ms,
    }
