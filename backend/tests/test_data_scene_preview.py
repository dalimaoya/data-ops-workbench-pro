"""Data-scene preview and date-rule smoke coverage."""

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

from app.database import Base
from app.models import (
    DataSceneDateRule,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    FieldConfig,
    TableConfig,
)
from app.services.data_scene_date_rules import save_scene_date_rules, suggest_scene_date_rules
from app.services.data_scene_dates import calc_date_rule_value, parse_date_like
from app.services.data_scene_preview import preview_data_scene_restore
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db, biz_db: Path):
    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE source_events (id INTEGER PRIMARY KEY, event_date TEXT, created_at TEXT)")
    raw.execute("CREATE TABLE scene_events (id INTEGER PRIMARY KEY, event_date TEXT, created_at TEXT)")
    raw.execute("INSERT INTO source_events VALUES (1, '2026-05-01 10:00:00', '2026-05-01 09:00:00')")
    raw.executemany(
        "INSERT INTO scene_events VALUES (?, ?, ?)",
        [
            (1, "2026-05-03 08:30:00", "2026-05-03 07:00:00"),
            (2, "2026-05-04 08:30:00", "2026-05-04 07:00:00"),
        ],
    )
    raw.commit()
    raw.close()

    ds = DatasourceConfig(
        datasource_code="SCENE_SQLITE",
        datasource_name="Scene SQLite",
        db_type="sqlite",
        host="",
        port=0,
        database_name="",
        schema_name=None,
        username="scene",
        password_encrypted=encrypt_password(""),
        charset="utf8",
        status="enabled",
    )
    db.add(ds)
    db.flush()

    table = TableConfig(
        table_config_code="TC_SCENE_EVENTS",
        datasource_id=ds.id,
        db_name=str(biz_db),
        schema_name=None,
        table_name="source_events",
        table_alias="接待事件",
        primary_key_fields="id",
        structure_version_hash="hash_v1",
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
            field_name="event_date",
            field_alias="事件时间",
            db_data_type="DATETIME",
            field_order_no=2,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="created_at",
            field_alias="创建时间",
            db_data_type="DATETIME",
            field_order_no=3,
        ),
    ])

    scene = DataSceneSnapshot(
        scene_no="SCN_TEST",
        scene_name="接待演示场景",
        datasource_id=ds.id,
        scope_type="selected",
        status="ready",
        baseline_date="2026-05-01",
        table_count=1,
        total_row_count=2,
        operator_user="admin",
    )
    db.add(scene)
    db.flush()

    item = DataSceneSnapshotItem(
        scene_id=scene.id,
        table_config_id=table.id,
        datasource_id=ds.id,
        source_table_name="source_events",
        source_db_name=str(biz_db),
        source_schema_name=None,
        snapshot_table_name="scene_events",
        scene_table_name="scene_events",
        record_count=2,
        structure_hash="hash_v1",
        copy_status="success",
    )
    db.add(item)
    db.flush()
    db.commit()
    return ds, table, scene, item


def test_date_rule_calculation_preserves_expected_shape():
    baseline = parse_date_like("2026-05-01")
    apply_dt = parse_date_like("2026-06-01")

    shifted = calc_date_rule_value(
        "2026-05-03 08:30:00",
        "DATETIME",
        "shift_by_apply_date",
        1,
        True,
        baseline,
        apply_dt,
    )
    assert shifted == "2026-06-04 08:30:00"

    applied = calc_date_rule_value(
        "2026-05-03 08:30:00",
        "DATE",
        "set_apply_date",
        -1,
        False,
        baseline,
        apply_dt,
    )
    assert applied == "2026-05-31"


def test_scene_date_rule_suggestions_preview_and_save_guard():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            ds, table, scene, item = _build_fixture(db, tmp_path / "biz.db")

            suggestions = suggest_scene_date_rules(db, scene.id)["items"]
            by_field = {row["field_name"]: row for row in suggestions}
            assert by_field["event_date"]["enabled"] == 1
            assert by_field["created_at"]["enabled"] == 0
            assert "审计时间" in by_field["created_at"]["remark"]

            saved = save_scene_date_rules(
                db,
                scene=scene,
                operator_user="admin",
                rules=[
                    SimpleNamespace(
                        scene_item_id=item.id,
                        table_config_id=table.id,
                        field_name="event_date",
                        rule_type="shift_by_apply_date",
                        offset_days=1,
                        preserve_time=1,
                        enabled=1,
                        remark="接待日期按启用日平移",
                    ),
                    SimpleNamespace(
                        scene_item_id=item.id,
                        table_config_id=999999,
                        field_name="event_date",
                        rule_type="shift_by_apply_date",
                        offset_days=0,
                        preserve_time=1,
                        enabled=1,
                        remark="错配规则应被忽略",
                    ),
                ],
            )
            assert saved["saved"] == 1

            preview = preview_data_scene_restore(
                db,
                scene=scene,
                datasource=ds,
                items=[item],
                source_type="scene",
                apply_date="2026-06-01",
            )
            assert preview["can_restore"] is True
            assert preview["total_source_rows"] == 1
            assert preview["total_restore_rows"] == 2
            assert preview["enabled_date_rule_count"] == 1
            assert preview["items"][0]["date_rule_samples"][0]["old_value"] == "2026-05-03 08:30:00"
            assert preview["items"][0]["date_rule_samples"][0]["new_value"] == "2026-06-04 08:30:00"

            stored_rules = db.query(DataSceneDateRule).filter(DataSceneDateRule.scene_id == scene.id).all()
            assert len(stored_rules) == 1
            assert stored_rules[0].table_config_id == table.id
        finally:
            db.close()


if __name__ == "__main__":
    test_date_rule_calculation_preserves_expected_shape()
    test_scene_date_rule_suggestions_preview_and_save_guard()
