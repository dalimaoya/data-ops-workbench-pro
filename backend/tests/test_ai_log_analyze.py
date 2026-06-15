"""AI log analysis should understand current rollback trigger names."""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import TableBackupVersion, TableConfig, UserAccount, _now_bjt
from app.routers.ai_log_analyze import _detect_anomalies, _generate_summary


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _admin_user() -> UserAccount:
    # superadmin short-circuits the table resource permission filter,
    # so the summary/anomaly helpers see all tables under test.
    return UserAccount(username="ai_log_test_admin", password_hash="x", role="superadmin")


def _build_rollback_fixture(db):
    table = TableConfig(
        table_config_code="TC_AI_LOG",
        datasource_id=1,
        db_name="biz",
        table_name="important_table",
        table_alias="关键业务表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add(table)
    db.flush()
    now = _now_bjt().replace(tzinfo=None)
    for idx in range(2):
        db.add(TableBackupVersion(
            backup_version_no=f"BK_ROLLBACK_{idx}",
            table_config_id=table.id,
            datasource_id=1,
            backup_table_name=f"pre_rb_{idx}",
            source_table_name=table.table_name,
            source_db_name="biz",
            trigger_type="triggered_by_rollback",
            related_writeback_batch_no=f"RB_{idx}",
            record_count=5,
            storage_status="valid",
            can_rollback=1,
            operator_user="admin",
            created_at=now - timedelta(minutes=idx),
        ))
    db.commit()
    return table, now


def test_ai_log_summary_counts_current_rollback_trigger_type():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            _table, now = _build_rollback_fixture(db)
            data = _generate_summary(db, now - timedelta(hours=1), now + timedelta(hours=1), None, _admin_user())

            assert data["stats"]["rollbacks"] == 2
            assert "发生 2 次版本回退" in data["summary_text"]
        finally:
            db.close()


def test_ai_log_anomaly_detects_consecutive_current_rollbacks():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            table, now = _build_rollback_fixture(db)
            anomalies = _detect_anomalies(db, now - timedelta(hours=1), now + timedelta(hours=1), table.id, _admin_user())

            rollback_anomalies = [item for item in anomalies if item["type"] == "consecutive_rollback"]
            assert rollback_anomalies
            assert rollback_anomalies[0]["detail"]["rollback_count"] == 2
            assert "关键业务表" in rollback_anomalies[0]["message"]
        finally:
            db.close()


if __name__ == "__main__":
    test_ai_log_summary_counts_current_rollback_trigger_type()
    test_ai_log_anomaly_detects_consecutive_current_rollbacks()
