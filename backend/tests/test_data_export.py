"""Export service audit coverage with a temp platform DB."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import DatasourceConfig, FieldConfig, SystemOperationLog, TableConfig
from app.services import data_export as data_export_module
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db):
    datasource = DatasourceConfig(
        datasource_code="EXPORT_SQLITE",
        datasource_name="Export SQLite",
        db_type="sqlite",
        host=":memory:",
        port=0,
        database_name=":memory:",
        username="ops",
        password_encrypted=encrypt_password(""),
        status="enabled",
    )
    db.add(datasource)
    db.flush()

    good_table = TableConfig(
        table_config_code="TC_EXPORT_GOOD",
        datasource_id=datasource.id,
        table_name="export_good",
        table_alias="可导出表",
        primary_key_fields="id",
        status="enabled",
    )
    bad_table = TableConfig(
        table_config_code="TC_EXPORT_BAD",
        datasource_id=datasource.id,
        table_name="export_bad",
        table_alias="失败表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add_all([good_table, bad_table])
    db.flush()

    db.add_all([
        FieldConfig(
            table_config_id=good_table.id,
            field_name="id",
            db_data_type="TEXT",
            field_order_no=1,
            is_primary_key=1,
        ),
        FieldConfig(
            table_config_id=bad_table.id,
            field_name="id",
            db_data_type="TEXT",
            field_order_no=1,
            is_primary_key=1,
        ),
    ])
    db.commit()
    return datasource, good_table, bad_table


def test_create_and_failed_export_task_records_system_logs():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            _, table, _ = _build_fixture(db)

            task = data_export_module.create_export_task(
                db,
                table_config=table,
                export_type="all",
                keyword=None,
                field_filters=None,
                unlocked=None,
                operator_user="admin",
            )

            created_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "创建导出任务",
            ).one()
            assert created_log.operation_status == "success"
            assert created_log.target_code == task.task_id
            assert created_log.target_name == table.table_name

            data_export_module._mark_export_task_failed(db, task, "database timeout")

            failed_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "异步导出模板",
                SystemOperationLog.operation_status == "failed",
            ).one()
            assert failed_log.target_code == task.task_id
            assert "database timeout" in failed_log.operation_message
        finally:
            db.close()


def test_batch_export_partial_failure_records_partial_system_log():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_execute = data_export_module.execute_template_export
        try:
            _, good_table, bad_table = _build_fixture(db)

            def fake_execute_template_export(*args, table_config, **kwargs):
                if table_config.id == good_table.id:
                    file_path = tmp_path / "good.xlsx"
                    file_path.write_bytes(b"ok")
                    return SimpleNamespace(file_path=str(file_path))
                if table_config.id == bad_table.id:
                    raise RuntimeError("remote table unavailable")
                raise AssertionError("unexpected table")

            data_export_module.execute_template_export = fake_execute_template_export
            result = data_export_module.execute_batch_export(
                db,
                table_config_ids=[good_table.id, bad_table.id],
                export_dir=str(tmp_path),
                operator_user="admin",
                user_role="admin",
            )

            assert result.exported_count == 1
            assert len(result.errors) == 1
            assert Path(result.zip_path).is_file()

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导出",
            ).one()
            assert log.operation_status == "partial"
            assert "1/2" in log.operation_message
            assert "remote table unavailable" in log.operation_message
        finally:
            data_export_module.execute_template_export = original_execute
            db.close()


def test_batch_export_all_failed_records_failed_system_log():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_execute = data_export_module.execute_template_export
        try:
            _, good_table, bad_table = _build_fixture(db)

            def fake_execute_template_export(*args, **kwargs):
                raise RuntimeError("permission denied")

            data_export_module.execute_template_export = fake_execute_template_export
            result = data_export_module.execute_batch_export(
                db,
                table_config_ids=[good_table.id, bad_table.id],
                export_dir=str(tmp_path),
                operator_user="admin",
                user_role="admin",
            )

            assert result.exported_count == 0
            assert len(result.errors) == 2
            assert not Path(result.zip_path).exists()

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导出",
            ).one()
            assert log.operation_status == "failed"
            assert "0/2" in log.operation_message
            assert "permission denied" in log.operation_message
        finally:
            data_export_module.execute_template_export = original_execute
            db.close()


if __name__ == "__main__":
    test_create_and_failed_export_task_records_system_logs()
    test_batch_export_partial_failure_records_partial_system_log()
    test_batch_export_all_failed_records_failed_system_log()
