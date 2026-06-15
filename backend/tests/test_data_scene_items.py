"""Data-scene item add/remove maintenance coverage."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app.database import Base
from app.models import (
    DataSceneDateRule,
    DataSceneSnapshotItem,
    FieldConfig,
    SystemOperationLog,
    TableConfig,
)
from app.services.data_scene_creation import add_tables_to_data_scene, remove_table_from_data_scene
from test_data_scene_preview import _build_fixture


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _add_metric_table_config(db, biz_db: Path, datasource_id: int) -> TableConfig:
    raw = sqlite3.connect(biz_db)
    try:
        raw.execute("CREATE TABLE source_metrics (id INTEGER PRIMARY KEY, metric_date TEXT, metric_value INTEGER)")
        raw.executemany(
            "INSERT INTO source_metrics VALUES (?, ?, ?)",
            [
                (1, "2026-05-02", 10),
                (2, "2026-05-03", 20),
            ],
        )
        raw.commit()
    finally:
        raw.close()

    table = TableConfig(
        table_config_code="TC_SCENE_METRICS",
        datasource_id=datasource_id,
        db_name=str(biz_db),
        schema_name=None,
        table_name="source_metrics",
        table_alias="接待指标",
        primary_key_fields="id",
        structure_version_hash="hash_metrics_v1",
        status="enabled",
    )
    db.add(table)
    db.flush()
    db.add_all([
        FieldConfig(
            table_config_id=table.id,
            field_name="id",
            db_data_type="INTEGER",
            field_order_no=1,
            is_primary_key=1,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="metric_date",
            field_alias="指标日期",
            db_data_type="DATE",
            field_order_no=2,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="metric_value",
            field_alias="指标值",
            db_data_type="INTEGER",
            field_order_no=3,
        ),
    ])
    db.commit()
    return table


def _table_names(biz_db: Path) -> set[str]:
    raw = sqlite3.connect(biz_db)
    try:
        return {
            row[0]
            for row in raw.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        raw.close()


def _table_rows(biz_db: Path, table_name: str) -> list[tuple]:
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute(f"SELECT * FROM {table_name} ORDER BY id").fetchall()
    finally:
        raw.close()


def test_add_tables_to_data_scene_creates_snapshot_and_editable_copy():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, _table, scene, _item = _build_fixture(db, biz_db)
            metric_table = _add_metric_table_config(db, biz_db, ds.id)

            add_tables_to_data_scene(
                db,
                scene=scene,
                datasource=ds,
                tables=[metric_table],
                operator_user="admin",
            )

            added_item = db.query(DataSceneSnapshotItem).filter(
                DataSceneSnapshotItem.scene_id == scene.id,
                DataSceneSnapshotItem.table_config_id == metric_table.id,
            ).one()
            names = _table_names(biz_db)
            assert added_item.copy_status == "success"
            assert added_item.record_count == 2
            assert added_item.snapshot_table_name in names
            assert added_item.scene_table_name in names
            assert _table_rows(biz_db, added_item.snapshot_table_name) == [
                (1, "2026-05-02", 10),
                (2, "2026-05-03", 20),
            ]
            assert _table_rows(biz_db, added_item.scene_table_name) == [
                (1, "2026-05-02", 10),
                (2, "2026-05-03", 20),
            ]
            assert scene.status == "ready"
            assert scene.table_count == 2
            assert scene.total_row_count == 4

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "新增场景表",
            ).one()
            assert log.operation_status == "success"
            assert "新增 1/1 张表" in log.operation_message
        finally:
            db.close()


def test_remove_table_from_data_scene_drops_copies_rules_and_refreshes_summary():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, _table, scene, _item = _build_fixture(db, biz_db)
            metric_table = _add_metric_table_config(db, biz_db, ds.id)
            add_tables_to_data_scene(
                db,
                scene=scene,
                datasource=ds,
                tables=[metric_table],
                operator_user="admin",
            )
            added_item = db.query(DataSceneSnapshotItem).filter(
                DataSceneSnapshotItem.scene_id == scene.id,
                DataSceneSnapshotItem.table_config_id == metric_table.id,
            ).one()
            db.add(DataSceneDateRule(
                scene_id=scene.id,
                table_config_id=metric_table.id,
                scene_item_id=added_item.id,
                field_name="metric_date",
                field_alias="指标日期",
                rule_type="shift_by_apply_date",
                enabled=1,
            ))
            db.commit()
            snapshot_table = added_item.snapshot_table_name
            scene_table = added_item.scene_table_name

            remove_table_from_data_scene(
                db,
                scene=scene,
                datasource=ds,
                item=added_item,
                operator_user="admin",
            )

            names = _table_names(biz_db)
            assert snapshot_table not in names
            assert scene_table not in names
            assert db.query(DataSceneSnapshotItem).filter(DataSceneSnapshotItem.id == added_item.id).first() is None
            assert db.query(DataSceneDateRule).filter(
                DataSceneDateRule.scene_id == scene.id,
                DataSceneDateRule.scene_item_id == added_item.id,
            ).count() == 0
            assert scene.status == "ready"
            assert scene.table_count == 1
            assert scene.total_row_count == 2

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "移除场景表",
            ).one()
            assert log.operation_status == "success"
            assert "接待指标" in log.operation_message
        finally:
            db.close()


if __name__ == "__main__":
    test_add_tables_to_data_scene_creates_snapshot_and_editable_copy()
    test_remove_table_from_data_scene_drops_copies_rules_and_refreshes_summary()
