"""Coverage for scheduler execution audit and in-app notifications."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import Notification, ScheduledTask, SystemOperationLog, UserAccount
from app.scheduler.engine import _record_task_result


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_scheduler_failure_records_system_log_and_admin_notification():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            db.add(UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled"))
            task = ScheduledTask(
                name="失败演练任务",
                type="data_export",
                schedule_json='{"type":"interval","hours":1}',
                enabled=0,
            )
            db.add(task)
            db.flush()

            _record_task_result(db, task, "failed", "No table_config_id in task config", 12)
            db.commit()

            log = db.query(SystemOperationLog).one()
            assert log.operation_module == "定时任务"
            assert log.operation_type == "执行任务"
            assert log.operation_status == "failed"
            assert log.operator_user == "scheduler"
            assert "失败演练任务" in log.operation_message

            notification = db.query(Notification).one()
            assert notification.title == "定时任务失败：失败演练任务"
            assert notification.type == "error"
            assert notification.related_url == "/log-center?tab=scheduler"
        finally:
            db.close()


if __name__ == "__main__":
    test_scheduler_failure_records_system_log_and_admin_notification()
