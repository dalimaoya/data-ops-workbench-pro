"""P2 slice 5: completion-rate (snapshot + legacy fallback), exempt, integrity, periods list."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FormFillTask, FormTaskAssignee, ProjectFolder, ProjectForm, UserAccount
from app.services.form_fill import (
    compute_task_completion_rate,
    create_form_submission,
    list_task_periods,
    review_form_submission,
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
    f1 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="A", path="/A", folder_type="fill")
    f2 = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="B", path="/B", folder_type="fill")
    db.add_all([f1, f2])
    db.flush()
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    form = ProjectForm(project_id=project.id, folder_id=root.id, table_config_id=1, form_code="F1",
                       form_name="表单", form_schema_json='{"fields":[]}', status="enabled")
    db.add(form)
    db.flush()
    return project, root, f1, f2, admin, form


def _task(db, project, form, folders, *, auto=1, created_by="admin"):
    global _seq
    _seq += 1
    task = FormFillTask(project_id=project.id, form_id=form.id, task_code=f"T{_seq}", task_name="任务",
                        target_folder_ids_json=json.dumps([f.id for f in folders]), cycle_type="once",
                        status="draft", auto_period=auto, created_by=created_by)
    db.add(task)
    db.flush()
    return task


def test_completion_rate_snapshot_increments_with_submissions():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _task(db, project, form, [f1, f2])
        update_form_task_status(db, user=admin, task_id=task.id, status="running")

        r0 = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r0["snapshot"] is True and r0["target_total"] == 2 and r0["completed_count"] == 0

        create_form_submission(db, user=admin, task_id=task.id, folder_id=f1.id, data={}, submit=True)
        r1 = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r1["completed_count"] == 1 and r1["completion_rate"] == 0.5

        create_form_submission(db, user=admin, task_id=task.id, folder_id=f2.id, data={}, submit=True)
        r2 = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r2["completed_count"] == 2 and r2["completion_rate"] == 1.0
    finally:
        db.close()


def test_approve_keeps_completed_and_exempt_reduces_effective_total():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _task(db, project, form, [f1, f2])
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        sub = create_form_submission(db, user=admin, task_id=task.id, folder_id=f1.id, data={}, submit=True)
        review_form_submission(db, user=admin, submission_id=sub.id, action="approve")
        r = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r["status_counts"].get("approved") == 1 and r["completed_count"] == 1

        # exempt the other folder's assignee -> effective_total drops to 1, rate recomputed
        other = db.query(FormTaskAssignee).filter(
            FormTaskAssignee.task_id == task.id, FormTaskAssignee.assignee_id == str(f2.id)).first()
        other.status = "exempt"
        db.flush()
        r2 = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r2["effective_total"] == 1 and r2["completion_rate"] == 1.0
    finally:
        db.close()


def test_legacy_task_completion_rate_fallback():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        task = _task(db, project, form, [f1, f2], auto=0)  # legacy, no snapshot
        update_form_task_status(db, user=admin, task_id=task.id, status="running")
        r = compute_task_completion_rate(db, user=admin, task_id=task.id)
        assert r["snapshot"] is False
        assert r["target_total"] == 2 and r["completed_count"] == 0  # no submissions yet
    finally:
        db.close()


def test_list_task_periods_persisted_vs_legacy():
    db = _session()
    try:
        project, _root, f1, f2, admin, form = _setup(db)
        auto_task = _task(db, project, form, [f1, f2], auto=1)
        update_form_task_status(db, user=admin, task_id=auto_task.id, status="running")
        res = list_task_periods(db, user=admin, task_id=auto_task.id)
        assert res["persisted"] is True and len(res["items"]) == 1

        legacy = _task(db, project, form, [f1], auto=0)
        update_form_task_status(db, user=admin, task_id=legacy.id, status="running")
        res2 = list_task_periods(db, user=admin, task_id=legacy.id)
        assert res2["persisted"] is False and len(res2["items"]) == 1
    finally:
        db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
