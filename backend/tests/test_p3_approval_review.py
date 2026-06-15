"""P3 S3-S7: fill-approval state machine, submit_mode (direct/draft_only), data review, change-mode."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    DatasourceConfig, FieldConfig, FormApprovalRecord, ProjectFolder, ProjectResourceBinding,
    TableConfig, UserAccount, WritebackLog,
)
from app.services.form_fill import (
    FormFillError, create_form_submission, create_form_task, create_project_form,
    decide_fill_approval, resolve_data_review, run_data_review, submit_form_submission,
    update_form_submit_mode,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.crypto import encrypt_password


def _env(tmp_path: Path):
    business_db = tmp_path / "business.db"
    with sqlite3.connect(business_db) as conn:
        conn.execute("CREATE TABLE indicator_report (id INTEGER PRIMARY KEY AUTOINCREMENT, report_date TEXT, amount REAL)")
        conn.commit()
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    folder = ProjectFolder(project_id=project.id, parent_id=root.id, folder_name="住建局", folder_type="fill", path="/住建局")
    db.add(folder)
    db.flush()
    table = TableConfig(project_id=project.id, table_config_code="TC1", datasource_id=1, db_name=str(business_db),
                        table_name="indicator_report", table_alias="指标", primary_key_fields="id", status="enabled")
    db.add(table)
    db.flush()
    db.add(ProjectResourceBinding(project_id=project.id, folder_id=folder.id, resource_type="table_config",
                                  resource_id=table.id, display_name="指标"))
    db.add_all([
        FieldConfig(table_config_id=table.id, field_name="id", db_data_type="INTEGER", field_order_no=1,
                    is_primary_key=1, is_editable=0, is_displayed=1),
        FieldConfig(table_config_id=table.id, field_name="report_date", db_data_type="DATE", field_order_no=2,
                    is_required=1, is_displayed=1),
        FieldConfig(table_config_id=table.id, field_name="amount", db_data_type="DECIMAL", field_order_no=3, is_displayed=1),
    ])
    db.add(DatasourceConfig(id=1, project_id=project.id, datasource_code="DS1", datasource_name="库", db_type="sqlite",
                            host=str(business_db), port=0, database_name=str(business_db), username="",
                            password_encrypted=encrypt_password(""), status="enabled"))
    users = {
        "manager": UserAccount(id=201, username="manager", password_hash="x", role="operator", status="enabled"),
        "filler": UserAccount(id=202, username="filler", password_hash="x", role="operator", status="enabled"),
        "reviewer": UserAccount(id=203, username="reviewer", password_hash="x", role="operator", status="enabled"),
        "fillonly": UserAccount(id=204, username="fillonly", password_hash="x", role="operator", status="enabled"),
    }
    db.add_all(list(users.values()))
    db.flush()
    grants = {
        "manager": ["view", "manage_form"],
        "filler": ["view", "fill", "submit", "writeback"],
        "reviewer": ["view", "approve", "writeback"],
        "fillonly": ["view", "fill", "submit"],
    }
    for name, actions in grants.items():
        upsert_folder_permission(db, project_id=project.id, folder_id=folder.id, subject_type="user",
                                 subject_id=str(users[name].id), actions=actions, operator="admin")
    db.flush()
    return db, project, folder, table, business_db, users


def _form_and_task(db, project, folder, table, users, *, submit_mode=None):
    form = create_project_form(db, user=users["manager"], project_id=project.id, folder_id=folder.id,
                               table_config_id=table.id, form_name="表单", status="enabled", submit_mode=submit_mode)
    task = create_form_task(db, user=users["manager"], form_id=form.id, task_name="T",
                            target_folder_ids=[folder.id], status="running", cycle_type="once")
    return form, task


def test_review_writeback_creates_pending_and_decide_transitions():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, _bdb, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users)  # default review_writeback
            sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                         data={"report_date": "2026-06-07", "amount": 18}, submit=True)
            rec = db.query(FormApprovalRecord).filter(
                FormApprovalRecord.target_id == sub.id, FormApprovalRecord.status == "pending").one()
            assert rec.approval_type == "fill_writeback" and rec.requested_by == "filler"

            decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
            assert db.get(FormApprovalRecord, rec.id).status == "approved"
            assert db.get(FormApprovalRecord, rec.id).approver_user == "reviewer"

            # return with per-row decisions on a second submission
            sub2 = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                          data={"report_date": "2026-06-08", "amount": 9}, submit=True)
            decide_fill_approval(db, user=users["reviewer"], submission_id=sub2.id, action="return",
                                 row_decisions=[{"row_key": "0", "decision": "return", "reason": "数值存疑"}])
            rec2 = db.query(FormApprovalRecord).filter(FormApprovalRecord.target_id == sub2.id).one()
            assert rec2.status == "returned" and rec2.row_decisions_json and "数值存疑" in rec2.row_decisions_json

            # reject on a third
            sub3 = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                          data={"report_date": "2026-06-09", "amount": 1}, submit=True)
            decided = decide_fill_approval(db, user=users["reviewer"], submission_id=sub3.id, action="reject")
            assert decided.status == "returned"
            assert db.query(FormApprovalRecord).filter(FormApprovalRecord.target_id == sub3.id).one().status == "rejected"
        finally:
            db.close()


def test_draft_only_blocks_submit():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, _bdb, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users, submit_mode="draft_only")
            draft = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                           data={"report_date": "2026-06-07", "amount": 5}, submit=False)
            assert draft.status == "draft"
            with pytest.raises(FormFillError):
                create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                       data={"report_date": "2026-06-07", "amount": 5}, submit=True)
            db.rollback()
            with pytest.raises(FormFillError):
                submit_form_submission(db, user=users["filler"], submission_id=draft.id)
        finally:
            db.close()


def test_direct_mode_auto_writes_back():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, business_db, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users, submit_mode="direct")
            sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                         data={"report_date": "2026-06-10", "amount": 42}, submit=True)
            assert sub.status == "written_back"
            rec = db.query(FormApprovalRecord).filter(
                FormApprovalRecord.target_id == sub.id, FormApprovalRecord.status == "approved").one()
            assert rec.decision_comment == "direct 模式自动通过"
            assert db.query(WritebackLog).count() >= 1
            with sqlite3.connect(business_db) as conn:
                rows = conn.execute("SELECT amount FROM indicator_report WHERE report_date='2026-06-10'").fetchall()
            assert rows == [(42.0,)]
        finally:
            db.close()


def test_direct_mode_fail_fast_without_writeback_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, business_db, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users, submit_mode="direct")
            with pytest.raises(FormFillError) as ei:
                create_form_submission(db, user=users["fillonly"], task_id=task.id, folder_id=folder.id,
                                       data={"report_date": "2026-06-11", "amount": 7}, submit=True)
            assert ei.value.status_code == 403
            db.rollback()
            assert db.query(FormApprovalRecord).count() == 0
            with sqlite3.connect(business_db) as conn:
                assert conn.execute("SELECT COUNT(*) FROM indicator_report").fetchone()[0] == 0
        finally:
            db.close()


def test_data_review_run_resolve_and_unsupported_type():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, _bdb, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users)
            # completeness on a task with an unfilled folder -> flagged
            rec = run_data_review(db, user=users["reviewer"], task_id=task.id, review_type="completeness", folder_id=folder.id)
            assert rec.review_status == "flagged" and rec.severity == "warn"
            resolved = resolve_data_review(db, user=users["reviewer"], review_id=rec.id, comment="已联系填报")
            assert resolved.review_status == "resolved"
            with pytest.raises(FormFillError):  # already resolved
                resolve_data_review(db, user=users["reviewer"], review_id=rec.id)
            with pytest.raises(FormFillError):  # consistency not wired yet
                run_data_review(db, user=users["reviewer"], task_id=task.id, review_type="consistency", folder_id=folder.id)
        finally:
            db.close()


def test_update_form_submit_mode():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, _bdb, users = _env(Path(tmp))
        try:
            form, _task = _form_and_task(db, project, folder, table, users)
            assert form.submit_mode == "review_writeback"
            updated = update_form_submit_mode(db, user=users["manager"], form_id=form.id, submit_mode="direct")
            assert updated.submit_mode == "direct"
            with pytest.raises(FormFillError):
                update_form_submit_mode(db, user=users["manager"], form_id=form.id, submit_mode="bogus")
        finally:
            db.close()


def test_completeness_review_passes_when_folder_filled():
    with tempfile.TemporaryDirectory() as tmp:
        db, project, folder, table, _bdb, users = _env(Path(tmp))
        try:
            _form, task = _form_and_task(db, project, folder, table, users)
            create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                   data={"report_date": "2026-06-07", "amount": 3}, submit=True)
            rec = run_data_review(db, user=users["reviewer"], task_id=task.id, review_type="completeness", folder_id=folder.id)
            assert rec.review_status == "passed"  # the only folder is filled -> not flagged
        finally:
            db.close()


if __name__ == "__main__":
    test_review_writeback_creates_pending_and_decide_transitions()
    test_direct_mode_auto_writes_back()
    test_data_review_run_resolve_and_unsupported_type()
    test_update_form_submit_mode()
    print("ok (run via pytest for the pytest.raises cases)")
