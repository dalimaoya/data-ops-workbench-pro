"""P2 slices 2+3: period_code pure fn, open/freeze/roll, idempotency, revive, denominator, legacy."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FormFillTask, FormTaskAssignee, FormTaskPeriod, ProjectFolder, UserAccount
from app.services.form_fill import (
    _period_code,
    open_period,
    roll_auto_periods,
    roll_periods,
    update_form_task_status,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder

_seq = 0


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _setup(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    f1 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="住建局", path="/住建局", folder_type="fill")
    f2 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="城管局", path="/城管局", folder_type="fill")
    db.add_all([f1, f2])
    db.flush()
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    op = UserAccount(id=2, username="op_noscope", password_hash="x", role="operator", status="enabled")
    db.add_all([admin, op])
    db.flush()
    return project, root, f1, f2, admin, op


def _task(db, project, folders, *, created_by="admin", cycle="once", auto=1, due=None):
    global _seq
    _seq += 1
    task = FormFillTask(
        project_id=project.id, form_id=1, task_code=f"T{_seq}", task_name="任务",
        target_folder_ids_json=json.dumps([f.id for f in folders]),
        cycle_type=cycle, due_at=due, status="draft", auto_period=auto, created_by=created_by,
    )
    db.add(task)
    db.flush()
    return task


def test_period_code_pure():
    ps = datetime(2026, 6, 15)
    assert _period_code("once", None) == "once"
    assert _period_code("monthly", None) == "once"          # no window -> once
    assert _period_code("monthly", ps) == "monthly:202606"
    assert _period_code("daily", ps) == "daily:20260615"
    iso = ps.isocalendar()
    assert _period_code("weekly", ps) == f"weekly:{iso[0]}W{iso[1]:02d}"
    assert _period_code("unknown", ps) == "once"            # unknown cycle -> once
    assert _period_code("weekly", ps) == _period_code("weekly", ps)  # idempotent


def test_open_period_freezes_denominator_and_is_idempotent():
    db = _session()
    try:
        project, _root, f1, f2, admin, _op = _setup(db)
        task = _task(db, project, [f1, f2], created_by="admin", cycle="monthly", due=datetime(2026, 6, 10, 18, 0))
        update_form_task_status(db, user=admin, task_id=task.id, status="running")

        periods = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).all()
        assert len(periods) == 1
        period = periods[0]
        assert period.target_total == 2  # both target folders (admin creator sees all)
        assert db.query(FormTaskAssignee).filter(FormTaskAssignee.period_id == period.id).count() == 2

        # idempotent: opening again creates no duplicate period/assignee
        open_period(db, task, operator="admin")
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).count() == 1
        assert db.query(FormTaskAssignee).filter(FormTaskAssignee.period_id == period.id).count() == 2
    finally:
        db.close()


def test_once_task_keeps_single_period_on_roll():
    db = _session()
    try:
        project, _root, f1, _f2, admin, _op = _setup(db)
        task = _task(db, project, [f1], created_by="admin", cycle="once", due=None)
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        roll_periods(db, task, operator="admin")
        roll_periods(db, task, operator="admin")
        rows = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).all()
        assert len(rows) == 1
        assert rows[0].period_code == "once" and rows[0].period_start is None
    finally:
        db.close()


def test_close_then_reopen_revives_same_period_without_refreeze():
    db = _session()
    try:
        project, _root, f1, f2, admin, _op = _setup(db)
        task = _task(db, project, [f1, f2], created_by="admin", cycle="once")
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        period = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).first()
        pid, total_before = period.id, period.target_total

        update_form_task_status(db, user=admin, task_id=task.id, status="closed")
        assert db.get(FormTaskPeriod, pid).status == "closed"

        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        revived = db.get(FormTaskPeriod, pid)
        assert revived.status in {"open", "overdue"}            # revived, not new
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).count() == 1
        assert revived.target_total == total_before             # not re-frozen
    finally:
        db.close()


def test_empty_denominator_when_creator_lacks_permission():
    db = _session()
    try:
        project, _root, f1, f2, admin, _op = _setup(db)
        # created by an operator with no folder grants -> permitted folders = []
        task = _task(db, project, [f1, f2], created_by="op_noscope", cycle="once")
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        period = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).first()
        assert period.target_total == 0
        assert db.query(FormTaskAssignee).filter(FormTaskAssignee.period_id == period.id).count() == 0
    finally:
        db.close()


def test_legacy_task_produces_no_period_rows():
    db = _session()
    try:
        project, _root, f1, _f2, admin, _op = _setup(db)
        task = _task(db, project, [f1], created_by="admin", cycle="monthly",
                     auto=0, due=datetime(2026, 6, 10, 18, 0))  # auto_period=0
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        update_form_task_status(db, user=admin, task_id=task.id, status="closed")
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id).count() == 0
        assert db.query(FormTaskAssignee).filter(FormTaskAssignee.task_id == task.id).count() == 0
    finally:
        db.close()


def test_roll_auto_periods_only_running_auto_tasks_and_idempotent():
    db = _session()
    try:
        project, _root, f1, _f2, admin, _op = _setup(db)
        due = datetime(2026, 6, 10, 18, 0)
        running_auto = _task(db, project, [f1], created_by="admin", cycle="monthly", auto=1, due=due)
        running_legacy = _task(db, project, [f1], created_by="admin", cycle="monthly", auto=0, due=due)
        draft_auto = _task(db, project, [f1], created_by="admin", cycle="monthly", auto=1, due=due)
        running_auto.status = "running"
        running_legacy.status = "running"  # draft_auto stays draft
        db.flush()

        res = roll_auto_periods(db, operator="scheduler")
        assert res["tasks"] == 1
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == running_auto.id).count() == 1
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == running_legacy.id).count() == 0  # auto_period=0
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == draft_auto.id).count() == 0       # not running

        # idempotent: a second roll opens no duplicate period
        roll_auto_periods(db, operator="scheduler")
        assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == running_auto.id).count() == 1
    finally:
        db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
