"""Unit coverage for the 填报核心重构 P-A2b collection-table column mapping +
input validation (pure logic, no DB)."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.form_fill._common import FormFillError
from app.services.form_fill.collection_table import (
    build_collection_columns,
    create_collection_table,
)


def test_build_columns_prepends_autoincrement_id_pk_per_dialect():
    for db_type, expect in (
        ("mysql", "BIGINT AUTO_INCREMENT"),
        ("postgresql", "BIGSERIAL"),
        ("sqlite", "INTEGER"),
        ("oracle", "BIGINT"),  # fallback
    ):
        cols = build_collection_columns(db_type, [{"name": "amount", "type": "number"}])
        assert cols[0].name == "id"
        assert cols[0].is_primary_key is True
        assert cols[0].is_nullable is False
        assert cols[0].type == expect


def test_build_columns_maps_business_types_and_required():
    fields = [
        {"name": "biz_code", "type": "string", "required": True},
        {"name": "qty", "type": "number"},
        {"name": "amt", "type": "decimal"},
        {"name": "done_date", "type": "date"},
        {"name": "done_at", "type": "datetime"},
        {"name": "is_ok", "type": "bool"},
        {"name": "note", "type": "text"},
        {"name": "title", "type": "string", "max_length": 80},
    ]
    cols = build_collection_columns("mysql", fields)
    by = {c.name: c for c in cols}
    assert by["biz_code"].type == "VARCHAR(255)" and by["biz_code"].is_nullable is False
    assert by["qty"].type == "INT" and by["qty"].is_nullable is True
    assert by["amt"].type == "DECIMAL(18,4)"
    assert by["done_date"].type == "DATE"
    assert by["done_at"].type == "DATETIME"
    assert by["is_ok"].type == "SMALLINT"
    assert by["note"].type == "TEXT"
    assert by["title"].type == "VARCHAR(80)"


def test_build_columns_sanitizes_unsafe_names_and_dedupes():
    # Chinese / unsafe names fall back to f1/f2…; collisions get suffixed
    cols = build_collection_columns("mysql", [
        {"name": "办件量", "type": "number"},   # not ascii-safe -> f1
        {"name": "1bad", "type": "string"},      # starts with digit -> f2
        {"name": "id", "type": "string"},        # collides with synthetic PK -> id_1
        {"name": "ok_col", "type": "string"},
    ])
    names = [c.name for c in cols]
    assert names[0] == "id"            # synthetic PK
    assert "f1" in names and "f2" in names
    assert "id_1" in names             # deduped against PK
    assert "ok_col" in names
    assert len(names) == len(set(names))  # all unique


def test_build_columns_carries_label_as_comment():
    cols = build_collection_columns("mysql", [
        {"name": "biz_code", "type": "string", "label": "业务编码", "comment": "办件唯一编码口径"},
        {"name": "qty", "type": "number", "label": "数量"},
    ])
    by = {c.name: c for c in cols}
    assert by["biz_code"].comment == "办件唯一编码口径"  # comment wins over label
    assert by["qty"].comment == "数量"                  # falls back to label


def test_create_collection_table_validates_before_touching_db():
    ds = type("DS", (), {"db_type": "mysql", "id": 1, "database_name": "d", "schema_name": None})()
    # invalid physical table name
    with pytest.raises(FormFillError):
        create_collection_table(db=None, datasource=ds, user=None, table_name="123bad",
                                table_alias=None, table_comment=None,
                                fields=[{"name": "a", "type": "string"}],
                                project_id=1, folder_id=None, origin="collection")
    # no columns
    with pytest.raises(FormFillError):
        create_collection_table(db=None, datasource=ds, user=None, table_name="fb_collect_ok",
                                table_alias=None, table_comment=None, fields=[],
                                project_id=1, folder_id=None, origin="collection")
    # bad origin
    with pytest.raises(FormFillError):
        create_collection_table(db=None, datasource=ds, user=None, table_name="fb_collect_ok",
                                table_alias=None, table_comment=None,
                                fields=[{"name": "a", "type": "string"}],
                                project_id=1, folder_id=None, origin="bogus")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
