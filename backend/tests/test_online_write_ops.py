"""Online write operation smoke coverage with a temp SQLite DB."""

from __future__ import annotations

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
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    WritebackLog,
)
from app.services.online_write_ops import (
    OnlineWriteError,
    execute_batch_insert,
    execute_clear_table,
    execute_delete_rows,
    execute_inline_update,
)
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db, biz_db: Path):
    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE ops_items (id TEXT PRIMARY KEY, name TEXT, updated_at TEXT)")
    raw.executemany(
        "INSERT INTO ops_items VALUES (?, ?, ?)",
        [
            ("1", "alpha", "2026-05-01 09:00:00"),
            ("2", "beta", "2026-05-02 09:00:00"),
        ],
    )
    raw.commit()
    raw.close()

    ds = DatasourceConfig(
        datasource_code="ONLINE_SQLITE",
        datasource_name="Online SQLite",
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
        table_config_code="TC_OPS_ITEMS",
        datasource_id=ds.id,
        db_name=str(biz_db),
        schema_name=None,
        table_name="ops_items",
        table_alias="运维数据",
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
            field_name="updated_at",
            field_alias="更新时间",
            db_data_type="TEXT",
            field_order_no=3,
            is_system_field=1,
        ),
    ]
    db.add_all(fields)
    db.commit()
    return ds, table, fields


def _rows(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute("SELECT id, name, updated_at FROM ops_items ORDER BY id").fetchall()
    finally:
        raw.close()


def _backup_tables(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return [
            row[0]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'ops_items_bak_%' ORDER BY name"
            ).fetchall()
        ]
    finally:
        raw.close()


def test_inline_update_records_backup_writeback_and_field_changes():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields = _build_fixture(db, biz_db)

            result = execute_inline_update(
                db,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                changes=[{"pk_values": {"id": "1"}, "updates": {"name": "alpha-updated", "updated_at": "ignored"}}],
                primary_key_fields=["id"],
                operator_user="admin",
                user_role="admin",
            )

            assert result.status == "success"
            assert result.updated == 1
            assert _rows(biz_db)[0] == ("1", "alpha-updated", "2026-05-01 09:00:00")

            backup = db.query(TableBackupVersion).one()
            assert backup.trigger_type == "triggered_by_inline_update"
            assert backup.record_count == 2
            assert backup.backup_table_name in _backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_batch_no == backup.related_writeback_batch_no
            assert writeback.backup_version_no == backup.backup_version_no
            assert writeback.updated_row_count == 1

            changes = db.query(FieldChangeLog).all()
            assert len(changes) == 1
            assert changes[0].field_name == "name"
            assert changes[0].old_value == "alpha"
            assert changes[0].new_value == "alpha-updated"

            log = db.query(SystemOperationLog).one()
            assert log.operation_module == "数据维护"
            assert log.operation_type == "在线编辑"
        finally:
            db.close()


def test_clear_table_failure_cleans_unrecorded_backup():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, _fields = _build_fixture(db, biz_db)
            raw = sqlite3.connect(biz_db)
            raw.execute(
                "CREATE TRIGGER block_ops_items_delete BEFORE DELETE ON ops_items "
                "BEGIN SELECT RAISE(ABORT, 'blocked delete'); END;"
            )
            raw.commit()
            raw.close()
            before_rows = _rows(biz_db)

            try:
                execute_clear_table(
                    db,
                    table_config=table,
                    datasource=ds,
                    datasource_password="",
                    operator_user="admin",
                )
                raise AssertionError("clear table should fail when delete trigger blocks it")
            except OnlineWriteError as exc:
                assert "blocked delete" in str(exc)

            assert _rows(biz_db) == before_rows
            assert _backup_tables(biz_db) == []
            assert db.query(TableBackupVersion).count() == 0
            assert db.query(WritebackLog).count() == 0
            assert db.query(SystemOperationLog).count() == 0
        finally:
            db.close()


def test_inline_update_missing_row_is_failed_not_success():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields = _build_fixture(db, biz_db)
            before_rows = _rows(biz_db)

            result = execute_inline_update(
                db,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                changes=[{"pk_values": {"id": "9"}, "updates": {"name": "missing"}}],
                primary_key_fields=["id"],
                operator_user="admin",
                user_role="admin",
            )

            assert result.status == "failed"
            assert result.success == 0
            assert result.failed == 1
            assert "row not found" in result.failed_details[0]["error"]
            assert _rows(biz_db) == before_rows

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_status == "failed"
            assert writeback.updated_row_count == 0
            assert writeback.failed_row_count == 1
            assert db.query(FieldChangeLog).count() == 0
        finally:
            db.close()


def test_delete_missing_row_is_failed_not_success():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields = _build_fixture(db, biz_db)
            before_rows = _rows(biz_db)

            result = execute_delete_rows(
                db,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                pk_values=["9"],
                primary_key_fields=["id"],
                operator_user="admin",
            )

            assert result.status == "failed"
            assert result.deleted == 0
            assert result.failed == 1
            assert "row not found" in result.failed_details[0]["error"]
            assert _rows(biz_db) == before_rows

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_status == "failed"
            assert writeback.deleted_row_count == 0
            assert writeback.failed_row_count == 1
            assert db.query(FieldChangeLog).count() == 0
        finally:
            db.close()


def test_batch_insert_partial_failure_records_backup_and_writeback():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields = _build_fixture(db, biz_db)

            result = execute_batch_insert(
                db,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                rows=[
                    {"id": "3", "name": "gamma", "updated_at": "2026-05-03 09:00:00"},
                    {"id": "1", "name": "duplicate", "updated_at": "2026-05-04 09:00:00"},
                ],
                primary_key_fields=["id"],
                operator_user="admin",
            )

            assert result.status == "partial"
            assert result.success == 1
            assert result.failed == 1
            assert result.failed_details[0]["row_num"] == 2
            assert _rows(biz_db) == [
                ("1", "alpha", "2026-05-01 09:00:00"),
                ("2", "beta", "2026-05-02 09:00:00"),
                ("3", "gamma", "2026-05-03 09:00:00"),
            ]

            backup = db.query(TableBackupVersion).one()
            assert backup.trigger_type == "triggered_by_batch_insert"
            assert backup.backup_version_no == result.backup_version_no
            assert backup.backup_table_name in _backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_status == "partial"
            assert writeback.inserted_row_count == 1
            assert writeback.failed_row_count == 1
            assert writeback.backup_version_no == backup.backup_version_no
        finally:
            db.close()


def test_batch_insert_all_failed_keeps_auditable_failed_writeback():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, fields = _build_fixture(db, biz_db)
            before_rows = _rows(biz_db)

            result = execute_batch_insert(
                db,
                table_config=table,
                datasource=ds,
                fields=fields,
                datasource_password="",
                rows=[
                    {"id": "1", "name": "duplicate-a", "updated_at": "2026-05-03 09:00:00"},
                    {"id": "2", "name": "duplicate-b", "updated_at": "2026-05-04 09:00:00"},
                ],
                primary_key_fields=["id"],
                operator_user="admin",
            )

            assert result.status == "failed"
            assert result.success == 0
            assert result.failed == 2
            assert _rows(biz_db) == before_rows

            backup = db.query(TableBackupVersion).one()
            assert backup.backup_table_name in _backup_tables(biz_db)

            writeback = db.query(WritebackLog).one()
            assert writeback.writeback_status == "failed"
            assert writeback.total_row_count == 2
            assert writeback.success_row_count == 0
            assert writeback.failed_row_count == 2

            log = db.query(SystemOperationLog).one()
            assert log.operation_type == "批量新增行"
            assert log.operation_status == "failed"
        finally:
            db.close()


if __name__ == "__main__":
    test_inline_update_records_backup_writeback_and_field_changes()
    test_clear_table_failure_cleans_unrecorded_backup()
    test_inline_update_missing_row_is_failed_not_success()
    test_delete_missing_row_is_failed_not_success()
    test_batch_insert_partial_failure_records_backup_and_writeback()
    test_batch_insert_all_failed_keeps_auditable_failed_writeback()
