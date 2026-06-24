"""P5-3 (sqlite): batch submission service — create/save/validate/submit state machine,
submit_mode branches (review_writeback opens batch approval, draft_only blocks, invalid
blocks), and batch approval decide (approve / partial-return). The direct + review writeback
paths (execute_batch_writeback) are covered by the real-MySQL suite."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FormApprovalRecord, FormSubmissionBatch, ProjectForm, UserAccount
from app.services.form_fill import (
    FormFillError,
    create_form_batch,
    decide_batch_approval,
    submit_form_batch,
    validate_batch,
)
from app.services.form_fill.batch_submissions import _batch_rows, save_batch_rows
from app.services.project_context import ensure_default_project, ensure_project_root_folder

SCHEMA = {"fields": [
    {"field_name": "id", "field_alias": "ID", "required": True, "editable": True},
    {"field_name": "name", "field_alias": "名称", "required": True, "editable": True},
    {"field_name": "amount", "field_alias": "金额", "editable": True},
]}


def _setup(submit_mode="review_writeback", multi_row=1):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    form = ProjectForm(project_id=project.id, folder_id=root.id, table_config_id=1, form_code="F1",
                       form_name="批量表单", form_schema_json=json.dumps(SCHEMA), multi_row_enabled=multi_row,
                       design_mode="schema", current_version_id=None, submit_mode=submit_mode,
                       status="enabled", created_by="admin", updated_by="admin")
    db.add(form)
    db.commit()
    return db, admin, form, root


def _rows(*data):
    return [{"data": d} for d in data]


def test_create_draft_and_gate():
    db, admin, form, root = _setup()
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a", "amount": "10"}, {"id": "2", "name": "b"}))
    db.commit()
    assert batch.status == "draft" and batch.row_total == 2
    assert len(_batch_rows(db, batch.id)) == 2
    # the row's stored data_json is the prepared physical-column data (writeback-ready)
    assert json.loads(_batch_rows(db, batch.id)[0].data_json)["id"] == "1"

    # multi_row_enabled=0 form is rejected
    db2, admin2, legacy_form, root2 = _setup(multi_row=0)
    with pytest.raises(FormFillError):
        create_form_batch(db2, user=admin2, form_id=legacy_form.id, folder_id=root2.id,
                          rows=_rows({"id": "1", "name": "a"}))


def test_validate_flags_invalid_rows():
    db, admin, form, root = _setup()
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}, {"id": "2"}))  # 2nd missing required name
    db.commit()
    report = validate_batch(db, user=admin, batch_id=batch.id)
    db.commit()
    assert report["total"] == 2 and report["invalid"] == 1 and report["valid"] is False
    # cell-level highlight: the invalid row's errors pinpoint the offending field
    invalid_row = next(r for r in report["rows"] if not r["valid"])
    assert "name" in [e.get("field") for e in invalid_row["errors"]]


def test_submit_review_opens_pending_batch_approval():
    db, admin, form, root = _setup("review_writeback")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}))
    db.commit()
    submit_form_batch(db, user=admin, batch_id=batch.id)
    db.commit()
    assert batch.status == "submitted" and batch.row_submitted == 1
    recs = db.query(FormApprovalRecord).filter(FormApprovalRecord.approval_target == "batch",
                                               FormApprovalRecord.target_id == batch.id,
                                               FormApprovalRecord.status == "pending").all()
    assert len(recs) == 1
    # re-submit blocked (not in draft/returned)
    with pytest.raises(FormFillError):
        submit_form_batch(db, user=admin, batch_id=batch.id)


def test_submit_draft_only_blocked():
    db, admin, form, root = _setup("draft_only")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}))
    db.commit()
    with pytest.raises(FormFillError):
        submit_form_batch(db, user=admin, batch_id=batch.id)
    db.rollback()
    assert db.query(FormSubmissionBatch).get(batch.id).status == "draft"


def test_submit_invalid_row_blocked():
    db, admin, form, root = _setup("review_writeback")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}, {"id": "2"}))  # invalid row
    db.commit()
    with pytest.raises(FormFillError):
        submit_form_batch(db, user=admin, batch_id=batch.id)
    db.rollback()
    assert db.query(FormSubmissionBatch).get(batch.id).status == "draft"


def test_decide_approve_and_partial_return():
    db, admin, form, root = _setup("review_writeback")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}, {"id": "2", "name": "b"}))
    db.commit()
    submit_form_batch(db, user=admin, batch_id=batch.id)
    db.commit()

    # approve -> all rows approved
    decide_batch_approval(db, user=admin, batch_id=batch.id, action="approve", comment="ok")
    db.commit()
    assert batch.status == "approved"
    assert all(r.row_status == "approved" for r in _batch_rows(db, batch.id))


def test_decide_partial_return():
    db, admin, form, root = _setup("review_writeback")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}, {"id": "2", "name": "b"}))
    db.commit()
    submit_form_batch(db, user=admin, batch_id=batch.id)
    db.commit()
    rows = _batch_rows(db, batch.id)
    target_uid = rows[0].row_uid

    decide_batch_approval(db, user=admin, batch_id=batch.id, action="return",
                          row_decisions=[{"row_key": target_uid, "decision": "return"}])
    db.commit()
    assert batch.status == "partially_returned"
    by_uid = {r.row_uid: r for r in _batch_rows(db, batch.id)}
    assert by_uid[target_uid].row_status == "returned"
    assert by_uid[rows[1].row_uid].row_status != "returned"


def test_partially_returned_batch_can_recover():
    """部分退回不再是死路:填报人能改被退回的行并重交,批次回 submitted 重新进审批
    (原来 partially_returned 不在可编辑集 → save/submit 都 400,整批锁死)。"""
    db, admin, form, root = _setup("review_writeback")
    batch = create_form_batch(db, user=admin, form_id=form.id, folder_id=root.id,
                              rows=_rows({"id": "1", "name": "a"}, {"id": "2", "name": "b"}))
    db.commit()
    submit_form_batch(db, user=admin, batch_id=batch.id)
    db.commit()
    target_uid = _batch_rows(db, batch.id)[0].row_uid
    decide_batch_approval(db, user=admin, batch_id=batch.id, action="return",
                          row_decisions=[{"row_key": target_uid, "decision": "return"}])
    db.commit()
    assert batch.status == "partially_returned"
    # 恢复:改数据 → 回 draft(原来这步抛 400 batch_modify_not_allowed)
    save_batch_rows(db, user=admin, batch_id=batch.id,
                    rows=_rows({"id": "1", "name": "a-fixed"}, {"id": "2", "name": "b"}))
    db.commit()
    assert batch.status == "draft"
    # 重交 → submitted + 重新开一轮审批(老实例已终态,起新 pending 记录)
    submit_form_batch(db, user=admin, batch_id=batch.id)
    db.commit()
    assert batch.status == "submitted"
    pend = db.query(FormApprovalRecord).filter(
        FormApprovalRecord.approval_target == "batch", FormApprovalRecord.target_id == batch.id,
        FormApprovalRecord.status == "pending").count()
    assert pend == 1
