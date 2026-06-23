"""HTTP + service tests for the approval center read APIs — v6 审批管理 P2.3."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import ApprovalInstance, ApprovalTask, UserAccount
from app.utils.auth import get_current_user


def _admin():
    return UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")


def _operator():
    return UserAccount(id=2, username="op", password_hash="x", role="operator", status="enabled")


@pytest.fixture()
def ctx(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: _admin()
    try:
        yield TestClient(app), Session
    finally:
        app.dependency_overrides.clear()


def _seed_instance(db, *, status="running", nodes, target_id=1):
    inst = ApprovalInstance(biz_type="fill_writeback", biz_target_type="submission", biz_target_id=target_id,
                            project_id=1, status=status, current_seq=0, total_nodes=len(nodes),
                            initiator_user="filler", nodes_json=json.dumps(nodes), created_by="x", updated_by="x")
    db.add(inst)
    db.flush()
    if status == "running":
        n = nodes[0]
        db.add(ApprovalTask(instance_id=inst.id, project_id=1, seq=0, node_name=n.get("node_name", "n"),
                            approver_source=n["approver_source"],
                            approver_value_json=json.dumps(n.get("approver_value") or []),
                            status="pending", created_by="x", updated_by="x"))
        db.flush()
    return inst


def test_overview_and_instances_scoped(ctx):
    c, Session = ctx
    s = Session()
    # fake biz targets (no real submission) -> only admin (is_admin_scope) can see them
    _seed_instance(s, status="running", nodes=[{"approver_source": "folder_approve"}], target_id=90001)
    _seed_instance(s, status="running", nodes=[{"approver_source": "specified_user", "approver_value": ["999"]}], target_id=90002)
    _seed_instance(s, status="approved", nodes=[{"approver_source": "folder_approve"}], target_id=90003)
    s.commit(); s.close()

    # admin sees all
    ov = c.get("/api/approval/overview").json()
    assert ov["running"] == 2 and ov["approved"] == 1 and ov["total"] == 3
    assert len(c.get("/api/approval/instances").json()["items"]) == 3
    assert len(c.get("/api/approval/instances", params={"status": "running"}).json()["items"]) == 2

    # non-admin with no grant on the (unresolvable) targets sees NOTHING — no cross-project leak
    app.dependency_overrides[get_current_user] = lambda: _operator()
    try:
        assert c.get("/api/approval/overview").json()["total"] == 0
        assert c.get("/api/approval/instances").json()["items"] == []
    finally:
        app.dependency_overrides[get_current_user] = lambda: _admin()


def test_my_tasks_scoped_to_actionable(ctx):
    c, _ = ctx
    s = ctx[1]()
    _seed_instance(s, status="running", nodes=[{"approver_source": "folder_approve", "node_name": "审批"}], target_id=90001)
    s.commit(); s.close()
    # admin: actor_authorized(bypass) + _can_act(admin) -> sees it
    assert len(c.get("/api/approval/my-tasks").json()["items"]) == 1
    # operator: passes actor_authorized(folder_approve) but FAILS _can_act (no approve on unresolvable target) -> excluded
    app.dependency_overrides[get_current_user] = lambda: _operator()
    try:
        assert c.get("/api/approval/my-tasks").json()["items"] == []
    finally:
        app.dependency_overrides[get_current_user] = lambda: _admin()


def test_my_tasks_via_real_submission(tmp_path):
    from test_p3_approval_review import _env, _form_and_task
    from app.services.form_fill import create_form_submission
    from app.routers.approval_center import my_approval_tasks

    db, project, folder, table, _bdb, users = _env(tmp_path)
    try:
        _form, task = _form_and_task(db, project, folder, table, users)  # review_writeback
        sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                     data={"report_date": "2026-06-07", "amount": 5}, submit=True)
        assert sub.status == "submitted"
        # instance was created AT SUBMIT -> the reviewer (holds folder approve) sees the pending task now
        rev = my_approval_tasks(db=db, user=users["reviewer"])["items"]
        assert any(t["biz_target_id"] == sub.id for t in rev)
        # the filler (no approve grant) does NOT see it (truthful list, no 通过→403 dead-end)
        flr = my_approval_tasks(db=db, user=users["filler"])["items"]
        assert all(t["biz_target_id"] != sub.id for t in flr)
    finally:
        db.close()
