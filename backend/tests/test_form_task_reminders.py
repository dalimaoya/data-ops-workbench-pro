"""P2 slice 6: reminder_log dual-write, manual remind (trigger), legacy scan kwargs unchanged."""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FormFillTask, FormTaskReminderLog, Notification, ProjectFolder, ProjectForm, UserAccount, _now_bjt
from app.services.form_fill import remind_task, scan_form_fill_task_reminders, update_form_task_status
from app.services.project_context import ensure_default_project, ensure_project_root_folder

_seq = 0


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _setup(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    f1 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="A", path="/A", folder_type="fill")
    f2 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="B", path="/B", folder_type="fill")
    db.add_all([f1, f2])
    db.flush()
    # superadmin & enabled -> a reminder recipient for every incomplete folder
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    form = ProjectForm(project_id=project.id, folder_id=root.id, table_config_id=1, form_code="F1",
                       form_name="表单", form_schema_json='{"fields":[]}', status="enabled")
    db.add(form)
    db.flush()
    return project, root, f1, f2, admin, form


def _overdue_task(db, project, form, folders, *, auto):
    global _seq
    _seq += 1
    task = FormFillTask(
        project_id=project.id, form_id=form.id, task_code=f"RT{_seq}", task_name="任务",
        target_folder_ids_json=json.dumps([f.id for f in folders]), cycle_type="once",
        due_at=_now_bjt() - timedelta(days=5), status="draft", auto_period=auto, created_by="admin",
    )
    db.add(task)
    db.flush()
    return task


def test_reminder_scan_dual_writes_log_with_notification_and_period():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _overdue_task(db, project, form, [f1, f2], auto=1)  # auto -> a period is opened
        update_form_task_status(db, user=admin, task_id=task.id, status="running")

        res = scan_form_fill_task_reminders(db, project_id=project.id)
        assert res["reminder_log_count"] >= 1
        logs = db.query(FormTaskReminderLog).filter(FormTaskReminderLog.task_id == task.id).all()
        assert logs and all(log.trigger == "scheduler" for log in logs)
        sent = [log for log in logs if log.result == "sent"]
        assert sent
        assert sent[0].notification_id is not None
        assert db.query(Notification).filter(Notification.id == sent[0].notification_id).first() is not None
        assert sent[0].period_id is not None  # once period was opened, so the log links it
    finally:
        db.close()


def test_manual_remind_writes_manual_trigger_log_even_for_legacy_task():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _overdue_task(db, project, form, [f1, f2], auto=0)  # legacy: no period
        update_form_task_status(db, user=admin, task_id=task.id, status="running")

        res = remind_task(db, user=admin, task_id=task.id)
        assert res["reminder_log_count"] >= 1
        manual = db.query(FormTaskReminderLog).filter(
            FormTaskReminderLog.task_id == task.id, FormTaskReminderLog.trigger == "manual").all()
        assert manual and all(log.result == "sent" for log in manual)
        assert all(log.period_id is None for log in manual)  # legacy task -> no period link
    finally:
        db.close()


def test_legacy_scan_call_without_new_kwargs_still_works():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _overdue_task(db, project, form, [f1, f2], auto=0)
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        # exactly the call shape scheduler/engine.py uses (no trigger / task_id kwargs)
        res = scan_form_fill_task_reminders(
            db, due_within_hours=24, include_overdue=True, suppress_within_hours=12,
            project_id=project.id, folder_id=None,
        )
        assert "reminder_log_count" in res and res["matched_task_count"] >= 1
    finally:
        db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
