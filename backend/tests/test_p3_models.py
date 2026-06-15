"""P3 S0-S2: submit_mode validation/resolver + FormApprovalRecord / DataReviewRecord models."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DataReviewRecord, DatasourceConfig, FormApprovalRecord, TableConfig, UserAccount
from app.services.form_fill import FormFillError, _resolve_submit_mode, create_project_form
from app.services.project_context import ensure_default_project, ensure_project_root_folder


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _setup(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    ds = DatasourceConfig(project_id=project.id, datasource_code="DS", datasource_name="DS", db_type="sqlite",
                          host=":memory:", port=0, database_name=":memory:", username="u", password_encrypted="", status="enabled")
    db.add(ds)
    db.flush()
    tc = TableConfig(project_id=project.id, table_config_code="TC", datasource_id=ds.id, table_name="t",
                     table_alias="表", primary_key_fields="id", status="enabled")
    db.add(tc)
    db.flush()
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    return project, root, tc, admin


def test_submit_mode_validation_and_resolver():
    db = _session()
    try:
        _, root, tc, admin = _setup(db)
        # None -> default review_writeback; "DIRECT" -> normalized direct
        f1 = create_project_form(db, user=admin, project_id=None, folder_id=root.id, table_config_id=tc.id,
                                 form_name="A", submit_mode=None)
        assert f1.submit_mode == "review_writeback"
        f2 = create_project_form(db, user=admin, project_id=None, folder_id=root.id, table_config_id=tc.id,
                                 form_name="B", submit_mode="DIRECT")
        assert f2.submit_mode == "direct"
        db.commit()  # persist valid forms before the rejected attempt
        # bogus rejected
        with pytest.raises(FormFillError):
            create_project_form(db, user=admin, project_id=None, folder_id=root.id, table_config_id=tc.id,
                                form_name="C", submit_mode="bogus")
        db.rollback()
        # resolver: known -> as-is; dirty in DB -> fallback
        assert _resolve_submit_mode(db, form_id=f2.id) == "direct"
        f2.submit_mode = "weird"
        db.flush()
        assert _resolve_submit_mode(db, form_id=f2.id) == "review_writeback"
    finally:
        db.close()


def test_form_approval_record_unique_pending():
    db = _session()
    try:
        _setup(db)
        db.add(FormApprovalRecord(approval_code="FAP1", project_id=1, target_id=5,
                                  approval_type="fill_writeback", status="pending", requested_by="u"))
        db.commit()
        # same (target, target_id, status) rejected
        db.add(FormApprovalRecord(approval_code="FAP2", project_id=1, target_id=5,
                                  approval_type="fill_writeback", status="pending", requested_by="u"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        # a terminal record for the same submission is allowed (different status)
        db.add(FormApprovalRecord(approval_code="FAP3", project_id=1, target_id=5,
                                  approval_type="fill_writeback", status="approved", requested_by="u"))
        db.commit()
        assert db.query(FormApprovalRecord).filter(FormApprovalRecord.target_id == 5).count() == 2
    finally:
        db.close()


def test_data_review_record_persists():
    db = _session()
    try:
        _setup(db)
        db.add(DataReviewRecord(project_id=1, review_code="DRR1", review_scope="task_period",
                                scope_ref_id="7", review_type="completeness", review_status="flagged",
                                severity="warn", finding_json='{"missing":[2]}'))
        db.commit()
        rec = db.query(DataReviewRecord).filter(DataReviewRecord.review_code == "DRR1").one()
        assert rec.review_status == "flagged" and rec.severity == "warn"
    finally:
        db.close()


if __name__ == "__main__":
    test_submit_mode_validation_and_resolver()
    test_data_review_record_persists()
    print("ok (run via pytest for IntegrityError cases)")
