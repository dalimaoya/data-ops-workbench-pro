"""P5-2 S1/S0 (sqlite, dialect-agnostic): per-row preview+executor dispatch, submission_row_id
audit anchor, row_pk_value backfill, and the record_writeback_activity anchor threading.
The transaction / partial-policy / backup behavior is covered by the real-MySQL suite."""

from __future__ import annotations

import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FieldChangeLog, FieldConfig, FormSubmissionRow, TableConfig
from app.services.db_ops import qualified_table
from app.services.form_fill import FormFillError
from app.services.form_fill.batch_writeback import _run_one_row
from app.services.writeback_recording import record_writeback_activity

SCHEMA = {"fields": [{"field_name": "id"}, {"field_name": "name"}, {"field_name": "amount"}]}


def _fields():
    def mkf(name, order, pk=0, editable=1, system=0):
        return FieldConfig(
            table_config_id=1, field_name=name, field_alias=name,
            db_data_type=("int" if name in ("id", "amount") else "varchar"), field_order_no=order,
            is_displayed=1, is_editable=editable, is_required=0, is_primary_key=pk, is_unique_key=0,
            is_system_field=system, include_in_export=1, include_in_import=1, created_by="t", updated_by="t",
        )
    # id is a non-editable PK -> empty id on insert means DB-generated (auto)
    return [mkf("id", 1, pk=1, editable=0), mkf("name", 2), mkf("amount", 3)]


def _table_config():
    return TableConfig(id=1, project_id=1, table_config_code="TC", datasource_id=1, table_name="t",
                       table_alias="t", db_name="main", schema_name=None, primary_key_fields="id",
                       config_version=1, allow_export_current=1, allow_export_all=1, allow_import_writeback=1,
                       allow_insert_rows=1, allow_delete_rows=1, template_reserved_blank_rows=0,
                       backup_keep_count=5, strict_template_version=0, strict_field_order=0, status="enabled",
                       created_by="t", updated_by="t")


def _row(rid, uid, data, pk=None, op=None):
    return FormSubmissionRow(id=rid, project_id=1, batch_id=1, row_no=rid, row_uid=uid,
                             row_pk_value=pk, operation_type=op, data_json=json.dumps(data),
                             row_status="submitted")


def test_run_one_row_insert_sets_anchor_and_backfills_pk():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, amount INTEGER)")
    qt = qualified_table("sqlite", "t", None)

    res = _run_one_row(cur, db_type="sqlite", table_qt=qt, fields=_fields(),
                       table_config=_table_config(), schema=SCHEMA,
                       row=_row(101, "r1", {"name": "alpha", "amount": "100"}))  # no pk -> insert
    conn.commit()

    assert res["kind"] == "insert"
    assert res["new_pk"] not in (None, "", "auto")          # backfilled from cur.lastrowid
    assert all(cl["submission_row_id"] == 101 for cl in res["change_logs"])  # audit anchor
    assert all(cl["row_pk_value"] not in (None, "", "auto") for cl in res["change_logs"])
    assert cur.execute("SELECT name, amount FROM t").fetchall() == [("alpha", 100)]
    conn.close()


def test_run_one_row_update_uses_pk_and_anchor():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, amount INTEGER)")
    cur.execute("INSERT INTO t (id, name, amount) VALUES (1, 'old', 5)")
    conn.commit()
    qt = qualified_table("sqlite", "t", None)

    res = _run_one_row(cur, db_type="sqlite", table_qt=qt, fields=_fields(),
                       table_config=_table_config(), schema=SCHEMA,
                       row=_row(102, "r2", {"id": "1", "name": "new"}, pk="1"))  # pk set -> update
    conn.commit()

    assert res["kind"] == "update"
    assert all(cl["submission_row_id"] == 102 for cl in res["change_logs"])
    assert all(cl["row_pk_value"] == "1" for cl in res["change_logs"])
    assert cur.execute("SELECT name FROM t WHERE id=1").fetchone() == ("new",)
    conn.close()


def test_run_one_row_update_without_identity_raises():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, amount INTEGER)")
    qt = qualified_table("sqlite", "t", None)
    # operation_type forces update but the PK value is empty -> must fail loudly, not silently
    with pytest.raises(FormFillError):
        _run_one_row(cur, db_type="sqlite", table_qt=qt, fields=_fields(),
                     table_config=_table_config(), schema=SCHEMA,
                     row=_row(103, "r3", {"name": "x"}, op="update"))
    conn.close()


def test_record_threads_submission_row_id_and_single_row_stays_null():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    tc = _table_config()
    db.add(tc)
    db.commit()
    # batch change_logs carry the anchor
    record_writeback_activity(
        db, tc, writeback_batch_no="WB1", backup_version_no="BK1", total_row_count=1,
        success_row_count=1, failed_row_count=0, inserted_row_count=1, status="success",
        message="m", change_logs=[{"row_pk_value": "7", "field_name": "name", "old_value": None,
                                   "new_value": "a", "change_type": "insert", "submission_row_id": 55}],
        operator_user="t", operation_module="填报管理", operation_type="执行批量填报回写")
    # single-row change_logs (no submission_row_id key) -> NULL
    record_writeback_activity(
        db, tc, writeback_batch_no="WB2", backup_version_no="BK2", total_row_count=1,
        success_row_count=1, failed_row_count=0, updated_row_count=1, status="success",
        message="m", change_logs=[{"row_pk_value": "8", "field_name": "name", "old_value": "a",
                                   "new_value": "b", "change_type": "update"}],
        operator_user="t")
    db.commit()

    anchored = db.query(FieldChangeLog).filter(FieldChangeLog.row_pk_value == "7").one()
    legacy = db.query(FieldChangeLog).filter(FieldChangeLog.row_pk_value == "8").one()
    assert anchored.submission_row_id == 55
    assert legacy.submission_row_id is None
    db.close()
