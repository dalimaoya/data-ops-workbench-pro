"""System settings audit coverage for AI config and plugin management."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import PluginStatus, SystemOperationLog, UserAccount, UserPluginPermission
# `test_connection` is a router endpoint; alias it so pytest does not collect it as a test.
from app.routers.ai_config import AIConfigUpdate, AITestRequest, put_config, test_connection as ai_test_connection
from app.routers.plugins import ToggleRequest, list_all_plugins, toggle_plugin_status
from app.utils.auth import create_access_token
from app.utils.plugin_guard import clear_cache, require_plugin_enabled


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _superadmin() -> UserAccount:
    return UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")


def _operator() -> UserAccount:
    return UserAccount(id=2, username="operator", password_hash="x", role="operator", status="enabled")


def test_ai_config_update_records_audit_without_secret_values():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            put_config(
                AIConfigUpdate(
                    ai_enabled=True,
                    engine_mode="cloud",
                    cloud_platform_name="deepseek",
                    cloud_api_protocol="openai",
                    cloud_api_url="https://api.example.test/v1",
                    cloud_api_key="sk-real-secret",
                    cloud_model_name="deepseek-chat",
                    feature_flags={"nl_query": True, "log_analyze": False},
                ),
                db=db,
                current_user=_superadmin(),
            )

            log = db.query(SystemOperationLog).one()
            assert log.operation_module == "AI配置"
            assert log.operation_type == "更新AI配置"
            assert log.operation_status == "success"
            assert "云端密钥=已更新" in log.operation_message
            assert "sk-real-secret" not in log.operation_message
        finally:
            db.close()


def test_ai_connection_test_records_failed_audit_result():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            with patch("app.ai.ai_client.AIClient.test_connection", return_value={"ok": False, "message": "timeout"}):
                result = asyncio.run(ai_test_connection(
                    AITestRequest(
                        api_protocol="openai",
                        api_url="https://api.example.test/v1",
                        api_key="sk-secret",
                        model_name="demo-model",
                        test_mode="cloud",
                    ),
                    db=db,
                    current_user=_superadmin(),
                ))

            assert result["ok"] is False
            log = db.query(SystemOperationLog).one()
            assert log.operation_module == "AI配置"
            assert log.operation_type == "测试AI连接"
            assert log.operation_status == "failed"
            assert "demo-model" in log.operation_message
            assert "sk-secret" not in log.operation_message
        finally:
            db.close()


def test_plugin_toggle_records_audit_log():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            with patch("app.routers.plugins.toggle_plugin", return_value=True):
                response = toggle_plugin_status(
                    "plugin-smart-import",
                    ToggleRequest(enabled=True),
                    db=db,
                    current_user=_superadmin(),
                )

            assert response.enabled is True
            log = db.query(SystemOperationLog).one()
            assert log.operation_module == "插件管理"
            assert log.operation_status == "success"
            assert log.target_code == "plugin-smart-import"
        finally:
            db.close()


def test_plugin_list_authorization_matches_role_boundary():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            def _plugins():
                return [
                    {"name": "plugin-backup", "layer": "builtin"},
                    {"name": "plugin-smart-import", "layer": "extension"},
                ]

            with patch("app.routers.plugins.get_all_plugins_full", side_effect=_plugins):
                response = list_all_plugins(current_user=_superadmin(), db=db)

            assert response["plugins"][0]["authorized"] is True
            assert response["plugins"][1]["authorized"] is True

            operator = _operator()
            db.add(operator)
            db.commit()
            with patch("app.routers.plugins.get_all_plugins_full", side_effect=_plugins):
                response = list_all_plugins(current_user=operator, db=db)

            assert response["plugins"][0]["authorized"] is True
            assert response["plugins"][1]["authorized"] is False

            db.add(UserPluginPermission(user_id=operator.id, plugin_name="plugin-smart-import"))
            db.commit()
            with patch("app.routers.plugins.get_all_plugins_full", side_effect=_plugins):
                response = list_all_plugins(current_user=operator, db=db)

            assert response["plugins"][1]["authorized"] is True
        finally:
            db.close()


def test_extension_plugin_api_guard_requires_user_plugin_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        clear_cache()
        try:
            operator = _operator()
            db.add(operator)
            db.add(PluginStatus(plugin_id="plugin-smart-import", enabled=True))
            db.commit()
            token = create_access_token({"sub": operator.username})
            request = SimpleNamespace(headers={"authorization": f"Bearer {token}"})
            guard = require_plugin_enabled("plugin-smart-import")

            try:
                guard(request, db=db)
            except HTTPException as exc:
                assert exc.status_code == 403
                assert "未开通插件" in str(exc.detail)
            else:
                raise AssertionError("extension plugin API guard should block users without plugin permission")

            db.add(UserPluginPermission(user_id=operator.id, plugin_name="plugin-smart-import"))
            db.commit()

            guard(request, db=db)
        finally:
            clear_cache()
            db.close()


def test_extension_plugin_api_guard_still_blocks_disabled_plugin_with_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        clear_cache()
        try:
            operator = _operator()
            db.add(operator)
            db.add(PluginStatus(plugin_id="plugin-smart-import", enabled=False))
            db.add(UserPluginPermission(user_id=operator.id, plugin_name="plugin-smart-import"))
            db.commit()
            token = create_access_token({"sub": operator.username})
            request = SimpleNamespace(headers={"authorization": f"Bearer {token}"})
            guard = require_plugin_enabled("plugin-smart-import")

            try:
                guard(request, db=db)
            except HTTPException as exc:
                assert exc.status_code == 403
                assert "未启用" in str(exc.detail)
            else:
                raise AssertionError("extension plugin API guard should block disabled plugins")
        finally:
            clear_cache()
            db.close()


if __name__ == "__main__":
    test_ai_config_update_records_audit_without_secret_values()
    test_ai_connection_test_records_failed_audit_result()
    test_plugin_toggle_records_audit_log()
    test_plugin_list_authorization_matches_role_boundary()
    test_extension_plugin_api_guard_requires_user_plugin_permission()
    test_extension_plugin_api_guard_still_blocks_disabled_plugin_with_permission()
