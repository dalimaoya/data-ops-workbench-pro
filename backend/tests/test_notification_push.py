"""Notification push event and log coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import TableConfig, UserAccount
from app.plugins.plugin_notification_push.routers import NotificationLog, get_logs
from app.services.import_task_recording import record_import_failure


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_notification_push_logs_include_payload():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            db.add(NotificationLog(
                channel_id=1,
                channel_name="测试 Webhook",
                channel_type="webhook",
                event_type="task_fail",
                payload="定时任务失败：示例",
                status="failed",
                error_message="Connection refused",
            ))
            db.commit()

            result = get_logs(limit=10, db=db, user=UserAccount(username="admin", password_hash="x", role="superadmin"))
            assert result["items"][0]["payload"] == "定时任务失败：示例"
            assert result["items"][0]["error_message"] == "Connection refused"
        finally:
            db.close()


def test_import_failure_triggers_external_import_event():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            table = TableConfig(
                table_config_code="TC_NOTIFY_IMPORT",
                datasource_id=1,
                table_name="orders",
                table_alias="订单表",
                primary_key_fields="id",
                status="enabled",
            )
            db.add(table)
            db.commit()

            with patch("app.plugins.plugin_notification_push.routers.send_notification_safe") as send_mock:
                record_import_failure(
                    db,
                    table,
                    datasource_id=1,
                    related_export_batch_no=None,
                    import_file_name="bad.xlsx",
                    import_file_path="/tmp/bad.xlsx",
                    template_version=1,
                    errors=[{"message": "主键缺失"}],
                    warnings=[],
                    validation_message="主键字段缺失",
                    operation_type="导入模板",
                    operation_message_template="导入模板 {file_name} 失败：主键字段缺失",
                    operator_user="admin",
                )

            assert send_mock.call_count == 1
            assert send_mock.call_args.args[0] == "import"
            assert "订单表" in send_mock.call_args.args[1]
            assert "bad.xlsx" in send_mock.call_args.args[1]
        finally:
            db.close()


if __name__ == "__main__":
    test_notification_push_logs_include_payload()
    test_import_failure_triggers_external_import_event()
