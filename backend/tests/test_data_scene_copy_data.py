"""Data-scene editable copy table coverage."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app.database import Base
from app.models import SystemOperationLog
from app.services.data_scene_copy_data import (
    DataSceneCopyDataError,
    bulk_adjust_scene_copy_date_field,
    get_scene_copy_rows,
    update_scene_copy_rows,
)
from test_data_scene_preview import _build_fixture


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _scene_rows(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute("SELECT id, event_date, created_at FROM scene_events ORDER BY id").fetchall()
    finally:
        raw.close()


def test_scene_copy_rows_keep_pk_readonly_but_allow_audit_date_fields():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            ds, table, scene, item = _build_fixture(db, tmp_path / "biz.db")

            data = get_scene_copy_rows(
                db,
                scene=scene,
                datasource=ds,
                item=item,
                table_config=table,
                keyword=None,
                page=1,
                page_size=20,
            )

            columns = {column["field_name"]: column for column in data["columns"]}
            assert columns["id"]["is_editable"] == 0
            assert columns["event_date"]["is_editable"] == 1
            assert columns["created_at"]["is_editable"] == 1
        finally:
            db.close()


def test_scene_copy_inline_update_rejects_missing_rows_and_readonly_only_changes():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, scene, item = _build_fixture(db, biz_db)

            updated = update_scene_copy_rows(
                db,
                scene=scene,
                datasource=ds,
                item=item,
                table_config=table,
                operator_user="admin",
                changes=[
                    SimpleNamespace(
                        pk_values={"id": 1},
                        updates={"created_at": "2026-06-01 12:00:00"},
                    )
                ],
            )
            assert updated == 1
            assert _scene_rows(biz_db)[0] == (1, "2026-05-03 08:30:00", "2026-06-01 12:00:00")

            try:
                update_scene_copy_rows(
                    db,
                    scene=scene,
                    datasource=ds,
                    item=item,
                    table_config=table,
                    operator_user="admin",
                    changes=[SimpleNamespace(pk_values={"id": 999}, updates={"created_at": "2026-06-02"})],
                )
                raise AssertionError("missing row update should fail")
            except DataSceneCopyDataError as exc:
                assert "未找到" in str(exc)

            try:
                update_scene_copy_rows(
                    db,
                    scene=scene,
                    datasource=ds,
                    item=item,
                    table_config=table,
                    operator_user="admin",
                    changes=[SimpleNamespace(pk_values={"id": 1}, updates={"id": 2})],
                )
                raise AssertionError("readonly-only update should fail")
            except DataSceneCopyDataError as exc:
                assert "可编辑字段" in str(exc)
        finally:
            db.close()


def test_bulk_adjust_scene_copy_date_field_updates_copy_rows_and_logs():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, scene, item = _build_fixture(db, biz_db)

            result = bulk_adjust_scene_copy_date_field(
                db,
                scene=scene,
                datasource=ds,
                item=item,
                table_config=table,
                field_name="event_date",
                rule_type="shift_by_apply_date",
                baseline_date=None,
                apply_date="2026-06-01",
                offset_days=1,
                preserve_time=1,
                operator_user="admin",
            )

            assert result["total_row_count"] == 2
            assert result["updated_row_count"] == 2
            assert result["skipped_row_count"] == 0
            assert _scene_rows(biz_db) == [
                (1, "2026-06-04 08:30:00", "2026-05-03 07:00:00"),
                (2, "2026-06-05 08:30:00", "2026-05-04 07:00:00"),
            ]

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "场景版本管理",
                SystemOperationLog.operation_type == "批量调整场景副本字段",
            ).one()
            assert "更新 2 行" in log.operation_message
        finally:
            db.close()


if __name__ == "__main__":
    test_scene_copy_rows_keep_pk_readonly_but_allow_audit_date_fields()
    test_scene_copy_inline_update_rejects_missing_rows_and_readonly_only_changes()
    test_bulk_adjust_scene_copy_date_field_updates_copy_rows_and_logs()
