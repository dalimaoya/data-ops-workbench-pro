"""Non-destructive data-scene restore execution coverage with a temp SQLite DB."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app.database import Base
from app.models import (
    DataSceneApplyJob,
    DataSceneDateRule,
    Notification,
    SystemOperationLog,
    TableBackupVersion,
    UserAccount,
    WritebackLog,
)
from app.services.data_scene_restore import (
    DataSceneRestoreError,
    build_restore_table_map,
    execute_data_scene_restore,
)
from test_data_scene_preview import _build_fixture


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _source_rows(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute("SELECT id, event_date, created_at FROM source_events ORDER BY id").fetchall()
    finally:
        raw.close()


def _pre_backup_tables(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return [
            row[0]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'dops_pre_%' ORDER BY name"
            ).fetchall()
        ]
    finally:
        raw.close()


def test_execute_scene_restore_records_backup_writeback_and_logs():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            db.add(UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled"))
            db.commit()
            ds, table, scene, item = _build_fixture(db, biz_db)
            db.add(DataSceneDateRule(
                scene_id=scene.id,
                table_config_id=table.id,
                scene_item_id=item.id,
                field_name="event_date",
                field_alias="事件时间",
                rule_type="shift_by_apply_date",
                offset_days=1,
                preserve_time=1,
                enabled=1,
            ))
            db.commit()

            table_map, mismatches = build_restore_table_map(db, items=[item])
            assert mismatches == []
            result = execute_data_scene_restore(
                db,
                scene=scene,
                datasource=ds,
                items=[item],
                table_map=table_map,
                source_type="scene",
                apply_date="2026-06-01",
                operator_user="admin",
            )

            assert result.restored_table_count == 1
            assert result.restored_row_count == 2
            assert len(result.pre_backups) == 1
            assert _source_rows(biz_db) == [
                (1, "2026-06-04 08:30:00", "2026-05-03 07:00:00"),
                (2, "2026-06-05 08:30:00", "2026-05-04 07:00:00"),
            ]

            job = db.query(DataSceneApplyJob).filter(DataSceneApplyJob.scene_id == scene.id).one()
            assert job.status == "success"
            assert job.table_count == 1
            assert job.total_row_count == 2

            backup = db.query(TableBackupVersion).one()
            assert backup.trigger_type == "triggered_by_scene_restore"
            assert backup.record_count == 1
            assert backup.backup_table_name in _pre_backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_batch_no == backup.related_writeback_batch_no
            assert writeback.backup_version_no == backup.backup_version_no
            assert writeback.inserted_row_count == 2
            assert writeback.updated_row_count == 2
            assert writeback.deleted_row_count == 1

            notification = db.query(Notification).one()
            assert notification.title == "场景恢复完成"
            assert "接待演示场景" in notification.message
            assert "接待事件" in notification.message
            assert notification.type == "success"
            assert notification.is_read == 0
            assert notification.related_url == f"/log-center?tab=writeback&writeback_batch_no={writeback.writeback_batch_no}"

            system_logs = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "场景版本管理"
            ).all()
            assert {log.operation_type for log in system_logs} == {"恢复场景版本"}
            assert any(log.operation_status == "success" for log in system_logs)
        finally:
            db.close()


def test_execute_scene_restore_failure_rolls_back_source_and_metadata():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, _table, scene, item = _build_fixture(db, biz_db)
            before_rows = _source_rows(biz_db)
            item.scene_table_name = "missing_scene_events"
            db.commit()

            table_map, mismatches = build_restore_table_map(db, items=[item])
            assert mismatches == []
            try:
                execute_data_scene_restore(
                    db,
                    scene=scene,
                    datasource=ds,
                    items=[item],
                    table_map=table_map,
                    source_type="scene",
                    apply_date="2026-06-01",
                    operator_user="admin",
                )
                raise AssertionError("restore should fail when scene table is missing")
            except DataSceneRestoreError as exc:
                assert "missing_scene_events" in str(exc)

            assert _source_rows(biz_db) == before_rows
            assert _pre_backup_tables(biz_db) == []
            assert db.query(TableBackupVersion).count() == 0
            assert db.query(WritebackLog).count() == 0

            job = db.query(DataSceneApplyJob).filter(DataSceneApplyJob.scene_id == scene.id).one()
            assert job.status == "failed"
            assert job.table_count == 0
            assert job.total_row_count == 0

            failed_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "场景版本管理",
                SystemOperationLog.operation_status == "failed",
            ).one()
            assert failed_log.operation_type == "恢复场景版本"
        finally:
            db.close()


def test_execute_scene_restore_keeps_pre_backup_when_metadata_logging_fails():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, _table, scene, item = _build_fixture(db, biz_db)

            table_map, mismatches = build_restore_table_map(db, items=[item])
            assert mismatches == []
            with patch(
                "app.services.data_scene_restore.record_writeback_activity",
                side_effect=RuntimeError("writeback log offline"),
            ):
                result = execute_data_scene_restore(
                    db,
                    scene=scene,
                    datasource=ds,
                    items=[item],
                    table_map=table_map,
                    source_type="scene",
                    apply_date="2026-06-01",
                    operator_user="admin",
                )

            assert result.status == "partial"
            assert result.warnings
            assert "真实表已恢复" in result.warnings[0]
            assert _source_rows(biz_db) == [
                (1, "2026-05-03 08:30:00", "2026-05-03 07:00:00"),
                (2, "2026-05-04 08:30:00", "2026-05-04 07:00:00"),
            ]
            assert _pre_backup_tables(biz_db)

            job = db.query(DataSceneApplyJob).filter(DataSceneApplyJob.scene_id == scene.id).one()
            assert job.status == "partial"
            assert job.table_count == 1
            assert job.total_row_count == 2

            assert db.query(TableBackupVersion).count() == 1
            assert db.query(WritebackLog).count() == 0

            partial_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "场景版本管理",
                SystemOperationLog.operation_status == "partial",
            ).one()
            assert partial_log.operation_type == "恢复场景版本"
            assert "留痕不完整" in partial_log.operation_message
        finally:
            db.close()


if __name__ == "__main__":
    test_execute_scene_restore_records_backup_writeback_and_logs()
    test_execute_scene_restore_failure_rolls_back_source_and_metadata()
    test_execute_scene_restore_keeps_pre_backup_when_metadata_logging_fails()
