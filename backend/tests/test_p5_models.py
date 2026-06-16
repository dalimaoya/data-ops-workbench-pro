"""P5-1 (gated multi-row): form_submission_batch/row tables, field_change_log audit-anchor
column, idempotent compat migration, and single-row zero-regression."""

from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FieldChangeLog, FormSubmissionBatch, FormSubmissionRow
from app.services.project_context import (
    _ensure_schema_migration_table,
    _run_p5_multirow_migration,
)


def test_p5_multirow_columns_migration_idempotent_and_default_preserving():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        # legacy field_change_log WITHOUT submission_row_id + a historical (single-row) row
        cur.execute(
            "CREATE TABLE field_change_log (id INTEGER PRIMARY KEY, writeback_log_id INTEGER, "
            "row_pk_value TEXT, field_name TEXT, change_type TEXT)"
        )
        cur.execute(
            "INSERT INTO field_change_log (id, writeback_log_id, row_pk_value, field_name, change_type) "
            "VALUES (1, 10, '7', 'amount', 'update')"
        )
        _ensure_schema_migration_table(cur)

        _run_p5_multirow_migration(cur)

        cols = {r[1] for r in cur.execute("PRAGMA table_info(field_change_log)")}
        assert "submission_row_id" in cols
        # legacy single-row row keeps baseline: anchor NULL
        assert cur.execute("SELECT submission_row_id FROM field_change_log WHERE id = 1").fetchone()[0] is None
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'p5_multirow_columns'"
        ).fetchone()[0] == 1

        # idempotent rerun adds nothing
        _run_p5_multirow_migration(cur)
        assert cur.execute("SELECT COUNT(*) FROM schema_migration").fetchone()[0] == 1
    finally:
        conn.close()


def test_new_p5_tables_defaults_and_unique():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        batch = FormSubmissionBatch(project_id=1, form_id=1, batch_code="B1", submitter_user="u")
        db.add(batch)
        db.commit()  # commit so B1 survives the duplicate-attempt rollback below
        # gated defaults: single-folder draft batch, all-or-nothing, zero counts
        assert batch.status == "draft"
        assert batch.partial_policy == "all_or_nothing"
        assert (batch.row_total, batch.row_draft, batch.row_failed) == (0, 0, 0)

        # batch_code is unique
        db.add(FormSubmissionBatch(project_id=1, form_id=1, batch_code="B1", submitter_user="u"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        batch = db.query(FormSubmissionBatch).filter(FormSubmissionBatch.batch_code == "B1").first()
        row = FormSubmissionRow(project_id=1, batch_id=batch.id, row_no=1, row_uid="r1", data_json="{}")
        db.add(row)
        db.commit()
        assert row.row_status == "draft" and row.row_pk_value is None  # insert candidate

        # (batch_id, row_uid) unique within a batch
        db.add(FormSubmissionRow(project_id=1, batch_id=batch.id, row_no=2, row_uid="r1"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_single_row_field_change_log_unaffected():
    """A field-change-log row written by the single-row path leaves submission_row_id NULL."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        log = FieldChangeLog(writeback_log_id=1, row_pk_value="3", field_name="name",
                             old_value="a", new_value="b", change_type="update")
        db.add(log)
        db.commit()
        assert log.submission_row_id is None
    finally:
        db.close()
