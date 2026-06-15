"""P2 Slice 1: form_fill_task +4 columns migration, new period/assignee/reminder tables + uniqueness."""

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
from app.models import FormFillTask, FormTaskAssignee, FormTaskPeriod, FormTaskReminderLog
from app.services.project_context import (
    _ensure_schema_migration_table,
    _run_form_task_period_columns_migration,
)


def test_form_task_period_columns_migration_idempotent_and_default_preserving():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        # legacy form_fill_task WITHOUT the new columns + a historical row
        cur.execute("CREATE TABLE form_fill_task (id INTEGER PRIMARY KEY, task_code TEXT, status TEXT)")
        cur.execute("INSERT INTO form_fill_task (id, task_code, status) VALUES (1, 'T1', 'running')")
        _ensure_schema_migration_table(cur)

        _run_form_task_period_columns_migration(cur)

        cols = {r[1] for r in cur.execute("PRAGMA table_info(form_fill_task)")}
        assert {"plan_config_json", "assignee_mode", "reminder_policy_json", "auto_period"} <= cols
        # legacy row keeps baseline behavior: folder assignee mode, periods OFF
        row = cur.execute("SELECT assignee_mode, auto_period, plan_config_json FROM form_fill_task WHERE id = 1").fetchone()
        assert row == ("folder", 0, None)
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'p2_form_task_period_columns'"
        ).fetchone()[0] == 1

        # idempotent rerun
        _run_form_task_period_columns_migration(cur)
        assert cur.execute("SELECT COUNT(*) FROM schema_migration").fetchone()[0] == 1
    finally:
        conn.close()


def test_new_p2_tables_and_unique_constraints():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        task = FormFillTask(project_id=1, form_id=1, task_code="T1", task_name="任务", target_folder_ids_json="[]")
        db.add(task)
        db.flush()
        assert task.auto_period == 0 and task.assignee_mode == "folder"  # defaults preserve legacy

        db.add(FormTaskPeriod(project_id=1, task_id=task.id, period_code="monthly:202606", target_total=3))
        db.commit()
        # duplicate (task_id, period_code) rejected
        db.add(FormTaskPeriod(project_id=1, task_id=task.id, period_code="monthly:202606"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        period = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).first()
        db.add(FormTaskAssignee(project_id=1, task_id=task.id, period_id=period.id, assignee_type="folder", assignee_id="2"))
        db.commit()
        # duplicate (task_id, period_id, assignee_type, assignee_id) rejected
        db.add(FormTaskAssignee(project_id=1, task_id=task.id, period_id=period.id, assignee_type="folder", assignee_id="2"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        db.add(FormTaskReminderLog(project_id=1, task_id=task.id, period_id=period.id, assignee_id="2",
                                   reminder_type="due_soon", sent_to=10, result="sent", notification_id=99))
        db.commit()
        assert db.query(FormTaskReminderLog).filter(FormTaskReminderLog.task_id == task.id).count() == 1
    finally:
        db.close()


if __name__ == "__main__":
    test_form_task_period_columns_migration_idempotent_and_default_preserving()
    # the unique-constraint test needs pytest.raises; run via pytest
    print("ok (run full file via pytest for the IntegrityError cases)")
