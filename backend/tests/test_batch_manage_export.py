"""Batch manage export audit status coverage."""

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
from app.models import DatasourceConfig, FieldConfig, SystemOperationLog, TableConfig, UserAccount
from app.services import batch_manage_export as batch_export_module
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db):
    datasource = DatasourceConfig(
        datasource_code="BATCH_EXPORT_SQLITE",
        datasource_name="Batch Export SQLite",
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
        table_config_code="TC_BATCH_EXPORT_GOOD",
        datasource_id=datasource.id,
        table_name="batch_good",
        table_alias="批量好表",
        primary_key_fields="id",
        status="enabled",
    )
    bad_table = TableConfig(
        table_config_code="TC_BATCH_EXPORT_BAD",
        datasource_id=datasource.id,
        table_name="batch_bad",
        table_alias="批量坏表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add_all([good_table, bad_table])
    db.flush()
    db.add_all([
        FieldConfig(
            table_config_id=good_table.id,
            field_name="id",
            field_alias="ID",
            db_data_type="TEXT",
            field_order_no=1,
            is_primary_key=1,
        ),
        FieldConfig(
            table_config_id=bad_table.id,
            field_name="id",
            field_alias="ID",
            db_data_type="TEXT",
            field_order_no=1,
            is_primary_key=1,
        ),
    ])
    user = UserAccount(username="admin", password_hash="x", role="admin", status="enabled")
    db.add(user)
    db.commit()
    return datasource, good_table, bad_table, user


def test_batch_manage_export_partial_fetch_failure_records_partial_log_and_headers():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_fetch = batch_export_module.fetch_sample_data
        try:
            datasource, good_table, bad_table, user = _build_fixture(db)

            def fake_fetch_sample_data(*args, table_name, **kwargs):
                if table_name == good_table.table_name:
                    return ["id"], [("1",)]
                if table_name == bad_table.table_name:
                    raise RuntimeError("network timeout")
                raise AssertionError("unexpected table")

            batch_export_module.fetch_sample_data = fake_fetch_sample_data
            response = batch_export_module.export_batch_tables(
                SimpleNamespace(
                    datasource_id=datasource.id,
                    table_ids=[good_table.id, bad_table.id],
                    format="multi_sheet",
                ),
                db,
                user,
                datasource,
            )

            assert response.headers["x-batch-export-status"] == "partial"
            assert response.headers["x-batch-export-success-count"] == "1"
            assert response.headers["x-batch-export-error-count"] == "1"

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导出",
            ).one()
            assert log.operation_status == "partial"
            assert "1/2" in log.operation_message
            assert "network timeout" in log.operation_message
        finally:
            batch_export_module.fetch_sample_data = original_fetch
            db.close()


def test_batch_manage_export_all_fetch_failed_records_failed_log_and_headers():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_fetch = batch_export_module.fetch_sample_data
        try:
            datasource, good_table, bad_table, user = _build_fixture(db)

            def fake_fetch_sample_data(*args, **kwargs):
                raise RuntimeError("permission denied")

            batch_export_module.fetch_sample_data = fake_fetch_sample_data
            response = batch_export_module.export_batch_tables(
                SimpleNamespace(
                    datasource_id=datasource.id,
                    table_ids=[good_table.id, bad_table.id],
                    format="zip",
                ),
                db,
                user,
                datasource,
            )

            assert response.headers["x-batch-export-status"] == "failed"
            assert response.headers["x-batch-export-success-count"] == "0"
            assert response.headers["x-batch-export-error-count"] == "2"

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导出",
            ).one()
            assert log.operation_status == "failed"
            assert "0/2" in log.operation_message
            assert "permission denied" in log.operation_message
        finally:
            batch_export_module.fetch_sample_data = original_fetch
            db.close()


if __name__ == "__main__":
    test_batch_manage_export_partial_fetch_failure_records_partial_log_and_headers()
    test_batch_manage_export_all_fetch_failed_records_failed_log_and_headers()
