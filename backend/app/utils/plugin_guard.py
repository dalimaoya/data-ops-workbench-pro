"""Plugin guard — runtime check whether an extension plugin is enabled and authorized.

Provides a FastAPI dependency factory that returns 403 when the requested
plugin is disabled in plugin_status or the current user is not authorized.
The menu/status helpers still use in-memory caching that is invalidated on
toggle, while route guards use the request-scoped DB session.
"""

import logging
from typing import Optional

from fastapi import Depends, HTTPException, Request

logger = logging.getLogger("plugin_guard")

# In-memory cache: plugin_id -> enabled (bool)
_cache: dict[str, bool] = {}


def _query_enabled(plugin_id: str) -> bool:
    """Query DB for plugin enabled state."""
    try:
        from app.database import SessionLocal
        from app.models import PluginStatus as PSModel

        db = SessionLocal()
        try:
            row = db.query(PSModel).filter(PSModel.plugin_id == plugin_id).first()
            return bool(row and row.enabled)
        finally:
            db.close()
    except Exception as e:
        logger.warning("plugin_guard: could not query plugin_status for %s: %s", plugin_id, e)
        return False


def is_plugin_enabled(plugin_id: str) -> bool:
    """Check if a plugin is enabled, using cache."""
    if plugin_id in _cache:
        return _cache[plugin_id]
    enabled = _query_enabled(plugin_id)
    _cache[plugin_id] = enabled
    return enabled


def is_plugin_enabled_in_db(plugin_id: str, db) -> bool:
    """Check plugin enabled state using the request-scoped DB session."""
    try:
        from app.models import PluginStatus as PSModel

        row = db.query(PSModel).filter(PSModel.plugin_id == plugin_id).first()
        return bool(row and row.enabled)
    except Exception as e:
        logger.warning("plugin_guard: could not query request DB for %s: %s", plugin_id, e)
        return False


def clear_cache(plugin_id: Optional[str] = None):
    """Clear cached enabled state. Call after toggle_plugin."""
    if plugin_id:
        _cache.pop(plugin_id, None)
        logger.info("plugin_guard: cleared cache for %s", plugin_id)
    else:
        _cache.clear()
        logger.info("plugin_guard: cleared all cache")


def has_active_trial(db) -> bool:
    """Return whether extension plugins are globally authorized by an active trial."""
    try:
        from app.models import TrialActivation, _now_bjt

        now = _now_bjt()
        return (
            db.query(TrialActivation)
            .filter(TrialActivation.expires_at > now.replace(tzinfo=None))
            .first()
            is not None
        )
    except Exception:
        return False


def _base_is_plugin_authorized_for_user(plugin_id: str, user, db) -> bool:
    """Check extension plugin authorization for the current account (baseline, pre-license)."""
    if user and getattr(user, "role", None) == "superadmin":
        return True
    if has_active_trial(db):
        return True
    if not user or not getattr(user, "id", None):
        return False
    try:
        from app.models import UserPluginPermission

        return (
            db.query(UserPluginPermission.id)
            .filter(
                UserPluginPermission.user_id == user.id,
                UserPluginPermission.plugin_name == plugin_id,
            )
            .first()
            is not None
        )
    except Exception:
        return False


def is_plugin_authorized_for_user(plugin_id: str, user, db) -> bool:
    """Baseline authorization, then narrowed by the offline license gate.
    P6: gate_plugin only tightens; when no license is present it returns base unchanged."""
    base = _base_is_plugin_authorized_for_user(plugin_id, user, db)
    try:
        from app.domains.license.gate import gate_plugin

        return gate_plugin(plugin_id, base, db)
    except Exception:
        return base  # license layer must never break existing authorization


def require_plugin_enabled(plugin_id: str):
    """Return a dependency that blocks disabled or unauthorized extension plugins."""

    def _guard(request: Request, db=Depends(_get_db_dependency)):
        if not is_plugin_enabled_in_db(plugin_id, db):
            raise HTTPException(
                status_code=403,
                detail=f"插件未启用，请在插件中心开启",
            )
        from app.utils.auth import get_current_user_optional

        user = get_current_user_optional(request, db)
        if not is_plugin_authorized_for_user(plugin_id, user, db):
            raise HTTPException(
                status_code=403,
                detail=f"当前账号未开通插件 {plugin_id}",
            )

    return _guard


def _get_db_dependency():
    from app.database import get_db

    yield from get_db()
