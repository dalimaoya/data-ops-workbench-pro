"""Import writeback smoke coverage with a temp SQLite DB."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldChangeLog,
    FieldConfig,
    ImportTaskLog,
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    WritebackLog,
)
from app.services import import_writeback as import_writeback_module
from app.services.import_reports import build_import_diff_response
from app.services.import_writeback import ImportWritebackError, execute_import_writeback
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db, biz_db: Path):
    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE ops_import (id TEXT PRIMARY KEY, name TEXT NOT NULL, qty INTEGER)")
    raw.executemany(
        "INSERT INTO ops_import VALUES (?, ?, ?)",
        [
            ("1", "alpha", 1),
            ("2", "beta", 2),
        ],
    )
    raw.commit()
    raw.close()

    ds = DatasourceConfig(
        datasource_code="IMPORT_SQLITE",
        datasource_name="Import SQLite",
        db_type="sqlite",
        host=str(biz_db),
        port=0,
        database_name=str(biz_db),
        schema_name=None,
        username="ops",
        password_encrypted=encrypt_password(""),
        charset="utf8",
        status="enabled",
    )
    db.add(ds)
    db.flush()

    table = TableConfig(
        table_config_code="TC_OPS_IMPORT",
        datasource_id=ds.id,
        db_name=str(biz_db),
        schema_name=None,
        table_name="ops_import",
        table_alias="导入回写数据",
        primary_key_fields="id",
        status="enabled",
    )
    db.add(table)
    db.flush()

    fields = [
        FieldConfig(
            table_config_id=table.id,
            field_name="id",
            db_data_type="TEXT",
            field_order_no=1,
            is_primary_key=1,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="name",
            field_alias="名称",
            db_data_type="TEXT",
            field_order_no=2,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="qty",
            field_alias="数量",
            db_data_type="INTEGER",
            field_order_no=3,
        ),
    ]
    db.add_all(fields)
    task = ImportTaskLog(
        import_batch_no="IMP_TEST_001",
        table_config_id=table.id,
        datasource_id=ds.id,
        import_file_name="import.xlsx",
        import_file_path=str(biz_db.parent / "import.xlsx"),
        template_version=1,
        total_row_count=2,
        passed_row_count=2,
        diff_row_count=1,
        new_row_count=1,
        validation_status="success",
        validation_message="ok",
        import_status="validated",
        operator_user="admin",
    )
    db.add(task)
    db.commit()
    return ds, table, fields, task


def _write_diff_file(tmp_path: Path) -> Path:
    diff_path = tmp_path / "diff.json"
    diff_payload = {
        "import_data": [
            {"row_num": 2, "pk_key": "1", "data": {"id": "1", "name": "alpha-new", "qty": 11}},
            {"row_num": 3, "pk_key": "2", "data": {"id": "2", "name": "beta", "qty": 2}},
            {"row_num": 4, "pk_key": "3", "data": {"id": "3", "name": "gamma", "qty": 3}},
        ],
        "new_rows": [
            {"row_num": 4, "pk_key": "3", "data": {"id": "3", "name": "gamma", "qty": 3}},
        ],
        "delete_rows": [],
        "diff_rows": [
            {"pk_key": "1", "field_name": "name", "old_value": "alpha", "new_value": "alpha-new", "change_type": "update"},
            {"pk_key": "1", "field_name": "qty", "old_value": "1", "new_value": "11", "change_type": "update"},
        ],
    }
    diff_path.write_text(json.dumps(diff_payload, ensure_ascii=False), encoding="utf-8")
    return diff_path


def _write_missing_update_diff_file(tmp_path: Path) -> Path:
    diff_path = tmp_path / "diff_missing.json"
    diff_payload = {
        "import_data": [
            {"row_num": 2, "pk_key": "9", "data": {"id": "9", "name": "missing", "qty": 9}},
        ],
        "new_rows": [],
        "delete_rows": [],
        "diff_rows": [
            {"pk_key": "9", "field_name": "name", "old_value": "old", "new_value": "missing", "change_type": "update"},
        ],
    }
    diff_path.write_text(json.dumps(diff_payload, ensure_ascii=False), encoding="utf-8")
    return diff_path


def _write_single_field_update_diff_file(tmp_path: Path) -> Path:
    diff_path = tmp_path / "diff_single_field.json"
    diff_payload = {
        "import_data": [
            {"row_num": 2, "pk_key": "1", "data": {"id": "1", "name": "alpha-new", "qty": 1}},
        ],
        "new_rows": [],
        "delete_rows": [],
        "diff_rows": [
            {"pk_key": "1", "field_name": "name", "old_value": "alpha", "new_value": "alpha-new", "change_type": "update"},
        ],
    }
    diff_path.write_text(json.dumps(diff_payload, ensure_ascii=False), encoding="utf-8")
    return diff_path


def _rows(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute("SELECT id, name, qty FROM ops_import ORDER BY id").fetchall()
    finally:
        raw.close()


def _backup_tables(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return [
            row[0]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'ops_import_bak_%' ORDER BY name"
            ).fetchall()
        ]
    finally:
        raw.close()


def test_import_writeback_records_backup_writeback_and_changes():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields, task = _build_fixture(db, biz_db)
            diff_path = _write_diff_file(tmp_path)

            result = execute_import_writeback(
                db,
                task=task,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                diff_file_path=str(diff_path),
                operator_user="admin",
            )

            assert result.status == "success"
            assert result.updated == 1
            assert result.inserted == 1
            assert _rows(biz_db) == [("1", "alpha-new", 11), ("2", "beta", 2), ("3", "gamma", 3)]

            backup = db.query(TableBackupVersion).one()
            assert backup.trigger_type == "triggered_by_writeback"
            assert backup.backup_version_no == result.backup_version_no
            assert backup.backup_table_name in _backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_batch_no == backup.related_writeback_batch_no
            assert writeback.backup_version_no == backup.backup_version_no
            assert writeback.updated_row_count == 1
            assert writeback.inserted_row_count == 1

            changes = db.query(FieldChangeLog).all()
            assert {(change.row_pk_value, change.field_name, change.change_type) for change in changes} == {
                ("1", "name", "update"),
                ("1", "qty", "update"),
                ("3", "id", "insert"),
                ("3", "name", "insert"),
                ("3", "qty", "insert"),
            }

            assert task.import_status == "confirmed"
            log = db.query(SystemOperationLog).one()
            assert log.operation_type == "执行回写"
        finally:
            db.close()


def test_import_writeback_fatal_failure_cleans_unrecorded_backup():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        original_execute_rows = import_writeback_module._execute_rows
        try:
            ds, table, fields, task = _build_fixture(db, biz_db)
            diff_path = _write_diff_file(tmp_path)
            before_rows = _rows(biz_db)

            def _raise_before_business_commit(*_args, **_kwargs):
                raise RuntimeError("forced writeback failure")

            import_writeback_module._execute_rows = _raise_before_business_commit
            try:
                execute_import_writeback(
                    db,
                    task=task,
                    table_config=table,
                    datasource=ds,
                    fields=fields,
                    datasource_password="",
                    diff_file_path=str(diff_path),
                    operator_user="admin",
                )
                raise AssertionError("import writeback should fail before business commit")
            except ImportWritebackError as exc:
                assert "forced writeback failure" in str(exc)

            assert _rows(biz_db) == before_rows
            assert _backup_tables(biz_db) == []
            assert db.query(TableBackupVersion).count() == 0
            assert db.query(WritebackLog).count() == 0
            assert db.query(SystemOperationLog).count() == 0
            db.refresh(task)
            assert task.import_status == "validated"
        finally:
            import_writeback_module._execute_rows = original_execute_rows
            db.close()


def test_import_writeback_missing_update_row_is_failed_not_success():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields, task = _build_fixture(db, biz_db)
            diff_path = _write_missing_update_diff_file(tmp_path)
            before_rows = _rows(biz_db)

            result = execute_import_writeback(
                db,
                task=task,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                diff_file_path=str(diff_path),
                operator_user="admin",
            )

            assert result.status == "failed"
            assert result.success == 0
            assert result.failed == 1
            assert "row not found" in result.failed_details[0]["error"]
            assert _rows(biz_db) == before_rows

            backup = db.query(TableBackupVersion).one()
            assert backup.trigger_type == "triggered_by_writeback"
            assert backup.backup_table_name in _backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_status == "failed"
            assert writeback.updated_row_count == 0
            assert writeback.failed_row_count == 1
            assert db.query(FieldChangeLog).count() == 0
        finally:
            db.close()


def test_import_writeback_updates_only_changed_fields():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields, task = _build_fixture(db, biz_db)
            raw = sqlite3.connect(biz_db)
            raw.execute("UPDATE ops_import SET qty = 9 WHERE id = '1'")
            raw.commit()
            raw.close()
            diff_path = _write_single_field_update_diff_file(tmp_path)

            result = execute_import_writeback(
                db,
                task=task,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                diff_file_path=str(diff_path),
                operator_user="admin",
            )

            assert result.status == "success"
            assert result.updated == 1
            assert result.inserted == 0
            assert _rows(biz_db) == [("1", "alpha-new", 9), ("2", "beta", 2)]
        finally:
            db.close()


def test_import_diff_response_includes_validation_errors():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields, task = _build_fixture(db, biz_db)
            del ds, fields
            task.error_detail_json = json.dumps([
                {
                    "row": 4,
                    "field": "qty",
                    "type": "data_type",
                    "value": "abc",
                    "message": "第 4 行数量应为整数",
                }
            ], ensure_ascii=False)
            task.failed_row_count = 1
            task.validation_status = "partial"
            db.commit()
            diff_payload = {
                "import_data": [],
                "new_rows": [],
                "delete_rows": [],
                "diff_rows": [],
            }
            (tmp_path / f"diff_{task.id}.json").write_text(json.dumps(diff_payload, ensure_ascii=False), encoding="utf-8")

            response = build_import_diff_response(task=task, table_config=table, upload_dir=str(tmp_path))

            assert response["failed_rows"] == 1
            assert response["errors"] == [
                {
                    "row": 4,
                    "field": "qty",
                    "type": "data_type",
                    "value": "abc",
                    "message": "第 4 行数量应为整数",
                }
            ]
        finally:
            db.close()


if __name__ == "__main__":
    test_import_writeback_records_backup_writeback_and_changes()
    test_import_writeback_fatal_failure_cleans_unrecorded_backup()
    test_import_writeback_missing_update_row_is_failed_not_success()
    test_import_diff_response_includes_validation_errors()
