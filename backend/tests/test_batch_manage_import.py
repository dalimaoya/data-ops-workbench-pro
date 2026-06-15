"""Batch import audit and execution-result coverage."""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import DatasourceConfig, SystemOperationLog, TableConfig, UserAccount
from app.services import batch_manage_import as batch_import_module
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db):
    datasource = DatasourceConfig(
        datasource_code="BATCH_IMPORT_SQLITE",
        datasource_name="Batch Import SQLite",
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
        table_config_code="TC_BATCH_IMPORT_GOOD",
        datasource_id=datasource.id,
        table_name="batch_import_good",
        table_alias="批量导入好表",
        primary_key_fields="id",
        status="enabled",
    )
    bad_table = TableConfig(
        table_config_code="TC_BATCH_IMPORT_BAD",
        datasource_id=datasource.id,
        table_name="batch_import_bad",
        table_alias="批量导入坏表",
        primary_key_fields="id",
        status="enabled",
    )
    user = UserAccount(username="admin", password_hash="x", role="admin", status="enabled")
    db.add_all([good_table, bad_table, user])
    db.commit()
    return datasource, good_table, bad_table, user


def _xlsx_bytes(*, table_config_id: int | None = None, sheet_name: str = "数据") -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(["id"])
    ws.append(["1"])
    if table_config_id is not None:
        meta = wb.create_sheet("_meta")
        meta.cell(row=1, column=1, value=json.dumps({"table_config_id": table_config_id}, ensure_ascii=False))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_batch_import_validation_records_failed_log_when_no_table_matches():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_import_dir = batch_import_module._IMPORT_DIR
        try:
            datasource, _, _, _ = _build_fixture(db)
            batch_import_module._IMPORT_DIR = str(Path(tmp) / "imports")
            upload = UploadFile(
                filename="unknown.xlsx",
                file=io.BytesIO(_xlsx_bytes(sheet_name="unknown_table")),
            )

            result = asyncio.run(batch_import_module.validate_batch_import(
                upload,
                datasource.id,
                db,
                operator_user="admin",
            ))

            assert result["data"]["status"] == "failed"
            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导入校验",
            ).one()
            assert log.operation_status == "failed"
            assert log.target_code == result["data"]["batch_import_id"]
            assert "匹配 0 张" in log.operation_message
        finally:
            batch_import_module._IMPORT_DIR = original_import_dir
            db.close()


def test_batch_import_confirm_partial_failure_records_partial_log_and_message():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_import_dir = batch_import_module._IMPORT_DIR
        original_upload_action = batch_import_module.import_template_upload_action
        try:
            _, good_table, bad_table, user = _build_fixture(db)
            batch_id = "batch_partial"
            save_dir = tmp_path / "imports" / batch_id
            save_dir.mkdir(parents=True)
            (save_dir / "good.xlsx").write_bytes(_xlsx_bytes(table_config_id=good_table.id))
            (save_dir / "bad.xlsx").write_bytes(_xlsx_bytes(table_config_id=bad_table.id))
            batch_import_module._IMPORT_DIR = str(tmp_path / "imports")

            def fake_upload_action(*, table_config_id, **kwargs):
                if table_config_id == good_table.id:
                    return {"task_id": 101, "import_batch_no": "IMP_GOOD", "validation_status": "success"}
                raise HTTPException(status_code=400, detail="validation failed")

            batch_import_module.import_template_upload_action = fake_upload_action
            result = asyncio.run(batch_import_module.confirm_batch_import(
                batch_import_module.BatchImportConfirmRequest(
                    batch_import_id=batch_id,
                    table_config_ids=[good_table.id, bad_table.id],
                ),
                db,
                user,
            ))

            assert result["data"]["status"] == "partial"
            assert result["data"]["succeeded"] == 1
            assert result["data"]["partial"] == 0
            assert result["data"]["failed"] == 1
            success_item = [item for item in result["data"]["results"] if item["status"] == "success"][0]
            assert success_item["import_task_id"] == 101
            assert success_item["message"].endswith("待差异预览/回写")
            failed_item = [item for item in result["data"]["results"] if item["status"] != "success"][0]
            assert failed_item["message"] == "validation failed"

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导入",
            ).one()
            assert log.operation_status == "partial"
            assert log.target_code == batch_id
            assert "1/2" in log.operation_message
            assert "validation failed" in log.operation_message
        finally:
            batch_import_module._IMPORT_DIR = original_import_dir
            batch_import_module.import_template_upload_action = original_upload_action
            db.close()


def test_batch_import_confirm_validation_partial_is_not_marked_complete_success():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_import_dir = batch_import_module._IMPORT_DIR
        original_upload_action = batch_import_module.import_template_upload_action
        try:
            _, good_table, _, user = _build_fixture(db)
            batch_id = "batch_validation_partial"
            save_dir = tmp_path / "imports" / batch_id
            save_dir.mkdir(parents=True)
            (save_dir / "good.xlsx").write_bytes(_xlsx_bytes(table_config_id=good_table.id))
            batch_import_module._IMPORT_DIR = str(tmp_path / "imports")

            def fake_upload_action(**kwargs):
                return {
                    "task_id": 202,
                    "import_batch_no": "IMP_PARTIAL",
                    "validation_status": "partial",
                    "failed": 2,
                    "diff_count": 3,
                }

            batch_import_module.import_template_upload_action = fake_upload_action
            result = asyncio.run(batch_import_module.confirm_batch_import(
                batch_import_module.BatchImportConfirmRequest(
                    batch_import_id=batch_id,
                    table_config_ids=[good_table.id],
                ),
                db,
                user,
            ))

            assert result["data"]["status"] == "partial"
            assert result["data"]["succeeded"] == 0
            assert result["data"]["partial"] == 1
            assert result["data"]["failed"] == 0
            item = result["data"]["results"][0]
            assert item["status"] == "partial"
            assert item["import_task_id"] == 202
            assert item["failed_rows"] == 2
            assert "校验部分通过" in item["message"]
        finally:
            batch_import_module._IMPORT_DIR = original_import_dir
            batch_import_module.import_template_upload_action = original_upload_action
            db.close()


def test_batch_import_confirm_all_failed_records_failed_log():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_import_dir = batch_import_module._IMPORT_DIR
        original_upload_action = batch_import_module.import_template_upload_action
        try:
            _, good_table, bad_table, user = _build_fixture(db)
            batch_id = "batch_failed"
            save_dir = tmp_path / "imports" / batch_id
            save_dir.mkdir(parents=True)
            (save_dir / "good.xlsx").write_bytes(_xlsx_bytes(table_config_id=good_table.id))
            (save_dir / "bad.xlsx").write_bytes(_xlsx_bytes(table_config_id=bad_table.id))
            batch_import_module._IMPORT_DIR = str(tmp_path / "imports")

            def fake_upload_action(**kwargs):
                raise RuntimeError("template metadata mismatch")

            batch_import_module.import_template_upload_action = fake_upload_action
            result = asyncio.run(batch_import_module.confirm_batch_import(
                batch_import_module.BatchImportConfirmRequest(
                    batch_import_id=batch_id,
                    table_config_ids=[good_table.id, bad_table.id],
                ),
                db,
                user,
            ))

            assert result["data"]["status"] == "failed"
            assert result["data"]["succeeded"] == 0
            assert result["data"]["failed"] == 2

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "批量导入",
            ).one()
            assert log.operation_status == "failed"
            assert "0/2" in log.operation_message
            assert "template metadata mismatch" in log.operation_message
        finally:
            batch_import_module._IMPORT_DIR = original_import_dir
            batch_import_module.import_template_upload_action = original_upload_action
            db.close()


if __name__ == "__main__":
    test_batch_import_validation_records_failed_log_when_no_table_matches()
    test_batch_import_confirm_partial_failure_records_partial_log_and_message()
    test_batch_import_confirm_validation_partial_is_not_marked_complete_success()
    test_batch_import_confirm_all_failed_records_failed_log()
