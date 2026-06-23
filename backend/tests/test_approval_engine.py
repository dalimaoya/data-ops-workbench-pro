"""Approval engine (v6 审批管理 P2.2): runtime state machine + subsumption of fill approval.

Standalone tests prove the multi-node sequential state machine; the integration test proves
decide_fill_approval routed through the engine keeps a submission 'submitted' through
intermediate nodes and only flips to 'approved' on the final node (so the writeback gate,
which reads status=='approved', still fires only once approval is fully complete).
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    ApprovalFlow, ApprovalFlowNode, ApprovalInstance, ApprovalTask,
    Department, FormApprovalRecord, FormSubmission, UserAccount,
)
from app.services import approval_engine


def _db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _flow(db, biz_type, node_specs, *, is_default=1, scope_type="global", scope_id=None):
    """node_specs: each item is a source string (no value) or a {source, value} dict."""
    f = ApprovalFlow(flow_name="f", biz_type=biz_type, scope_type=scope_type, scope_id=scope_id,
                     status="enabled", is_default=is_default, created_by="admin", updated_by="admin")
    db.add(f)
    db.flush()
    for i, spec in enumerate(node_specs):
        src = spec if isinstance(spec, str) else spec.get("source")
        val = [] if isinstance(spec, str) else (spec.get("value") or [])
        db.add(ApprovalFlowNode(flow_id=f.id, node_name=f"n{i}", seq=i, approver_source=src,
                                approver_value_json=json.dumps(val) if val else None,
                                multi_mode="any", reject_strategy="to_initiator", created_by="admin", updated_by="admin"))
    db.flush()
    return f


def _inst(db, nodes, *, initiator="filler", current_seq=0):
    inst = ApprovalInstance(biz_type="generic", biz_target_type="submission", biz_target_id=1,
                            project_id=1, status="running", current_seq=current_seq, total_nodes=len(nodes),
                            initiator_user=initiator, nodes_json=json.dumps(nodes), created_by="x", updated_by="x")
    db.add(inst)
    db.flush()
    return inst


def _user(uid, username, role="operator", department_id=None):
    return UserAccount(id=uid, username=username, password_hash="x", role=role, status="enabled",
                       department_id=department_id)


def test_resolve_flow_defaults_to_builtin_single_node(tmp_path):
    db = _db(tmp_path)
    try:
        flow_id, nodes = approval_engine.resolve_flow(db, biz_type="fill_writeback")
        assert flow_id is None
        assert len(nodes) == 1 and nodes[0]["approver_source"] == "folder_approve"
    finally:
        db.close()


def test_resolve_flow_prefers_scoped_then_default(tmp_path):
    db = _db(tmp_path)
    try:
        default = _flow(db, "fill_writeback", ["role"], is_default=1)
        scoped = _flow(db, "fill_writeback", ["dept_leader", "role"], is_default=0, scope_type="form", scope_id=7)
        fid, nodes = approval_engine.resolve_flow(db, biz_type="fill_writeback", scope_form_id=7)
        assert fid == scoped.id and len(nodes) == 2
        fid2, nodes2 = approval_engine.resolve_flow(db, biz_type="fill_writeback", scope_form_id=999)
        assert fid2 == default.id and len(nodes2) == 1
    finally:
        db.close()


def test_engine_single_node_approve_is_terminal(tmp_path):
    db = _db(tmp_path)
    try:
        inst = approval_engine.start_instance(db, biz_type="fill_writeback", target_type="submission",
                                              target_id=1, project_id=1, initiator="filler")
        assert inst.total_nodes == 1 and inst.status == "running"
        res = approval_engine.advance(db, instance=inst, action="approve", actor="reviewer")
        db.flush()  # advance defers flush to the caller; force it for the SQL count below
        assert res.terminal and res.decision == "approve" and inst.status == "approved"
        assert db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == inst.id, ApprovalTask.status == "approved").count() == 1
    finally:
        db.close()


def test_engine_two_node_keeps_running_until_final_approve(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "fill_writeback", ["dept_leader", "role"], is_default=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=1, project_id=1, initiator="filler")
        assert inst.total_nodes == 2
        r1 = approval_engine.advance(db, instance=inst, action="approve", actor="leader")
        assert not r1.terminal and inst.status == "running" and inst.current_seq == 1
        # get_or_start returns the SAME live instance, not a new one
        again = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                      target_id=1, project_id=1, initiator="filler")
        assert again.id == inst.id
        r2 = approval_engine.advance(db, instance=inst, action="approve", actor="director")
        assert r2.terminal and inst.status == "approved"
        tasks = db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == inst.id).order_by(ApprovalTask.seq).all()
        assert [t.actor_user for t in tasks] == ["leader", "director"]
    finally:
        db.close()


def test_engine_return_is_terminal_at_any_node(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "fill_writeback", ["dept_leader", "role"], is_default=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=5, project_id=1, initiator="filler")
        res = approval_engine.advance(db, instance=inst, action="return", actor="leader", comment="补充材料")
        assert res.terminal and res.decision == "return" and inst.status == "returned"
    finally:
        db.close()


def test_resolve_flow_two_defaults_picks_latest(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "generic", ["role"], is_default=1)
        f2 = _flow(db, "generic", ["dept_leader"], is_default=1)  # DB-direct style: two defaults coexist
        fid, _nodes = approval_engine.resolve_flow(db, biz_type="generic")
        assert fid == f2.id  # latest (max id) wins deterministically, never order-dependent
    finally:
        db.close()


def test_engine_advance_on_terminal_instance_is_noop(tmp_path):
    db = _db(tmp_path)
    try:
        inst = approval_engine.start_instance(db, biz_type="generic", target_type="submission",
                                              target_id=9, project_id=1, initiator="filler")
        approval_engine.advance(db, instance=inst, action="approve", actor="r")  # terminal approved
        db.flush()
        before = db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id).count()
        # advancing an already-terminal instance is an idempotent no-op (no re-open, no re-stamp)
        res = approval_engine.advance(db, instance=inst, action="approve", actor="r2")
        db.flush()
        assert res.terminal and inst.status == "approved"
        assert db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id).count() == before
    finally:
        db.close()


def test_actor_authorized_role_specified_initiator(tmp_path):
    db = _db(tmp_path)
    try:
        # role: 用非 admin 角色,确保走角色匹配而非 admin 旁路
        inst = _inst(db, [{"approver_source": "role", "approver_value": ["operator"]}])
        assert approval_engine.actor_authorized(db, instance=inst, user=_user(1, "a", role="operator")) is True
        assert approval_engine.actor_authorized(db, instance=inst, user=_user(2, "b", role="viewer")) is False
        # specified_user
        inst2 = _inst(db, [{"approver_source": "specified_user", "approver_value": ["7"]}])
        assert approval_engine.actor_authorized(db, instance=inst2, user=_user(7, "u7")) is True
        assert approval_engine.actor_authorized(db, instance=inst2, user=_user(8, "u8")) is False
        # initiator
        inst3 = _inst(db, [{"approver_source": "initiator"}], initiator="filler")
        assert approval_engine.actor_authorized(db, instance=inst3, user=_user(9, "filler")) is True
        assert approval_engine.actor_authorized(db, instance=inst3, user=_user(10, "other")) is False
    finally:
        db.close()


def test_actor_authorized_dept_leader_and_bypass(tmp_path):
    db = _db(tmp_path)
    try:
        db.add(Department(id=1, dept_name="财政局", path="/x/", leader_user_id=500, created_by="x", updated_by="x"))
        db.add(_user(300, "filler", department_id=1))  # initiator in dept 1
        db.flush()
        inst = _inst(db, [{"approver_source": "dept_leader"}], initiator="filler")
        assert approval_engine.actor_authorized(db, instance=inst, user=_user(500, "leader")) is True
        assert approval_engine.actor_authorized(db, instance=inst, user=_user(501, "notleader")) is False
        # admin/superadmin 旁路任意配置节点;folder_approve 默认节点恒放行
        role_inst = _inst(db, [{"approver_source": "role", "approver_value": ["operator"]}])
        assert approval_engine.actor_authorized(db, instance=role_inst, user=_user(1, "boss", role="superadmin")) is True
        fa = _inst(db, [{"approver_source": "folder_approve"}])
        assert approval_engine.actor_authorized(db, instance=fa, user=_user(2, "anyone", role="viewer")) is True
    finally:
        db.close()


def test_decide_fill_approval_multi_node_keeps_submitted_until_final(tmp_path):
    # Reuse the full fill-approval harness from test_p3_approval_review.
    from test_p3_approval_review import _env, _form_and_task
    from app.services.form_fill import create_form_submission, decide_fill_approval

    db, project, folder, table, _bdb, users = _env(tmp_path)
    try:
        _form, task = _form_and_task(db, project, folder, table, users)
        # 2-node flow; the reviewer (who holds folder 'approve') is the designated approver of both nodes.
        rid = str(users["reviewer"].id)
        _flow(db, "fill_writeback",
              [{"source": "specified_user", "value": [rid]}, {"source": "specified_user", "value": [rid]}],
              is_default=1)
        sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                     data={"report_date": "2026-06-07", "amount": 18}, submit=True)
        assert sub.status == "submitted"
        # node 1 approve -> engine intermediate -> submission STAYS submitted, no approved-mirror
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        assert db.get(FormSubmission, sub.id).status == "submitted"
        assert db.query(FormApprovalRecord).filter(
            FormApprovalRecord.target_id == sub.id, FormApprovalRecord.status == "pending").count() == 1
        # node 2 approve -> terminal -> submission flips to approved (writeback gate now open)
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        assert db.get(FormSubmission, sub.id).status == "approved"
        assert db.query(FormApprovalRecord).filter(
            FormApprovalRecord.target_id == sub.id, FormApprovalRecord.status == "approved").count() == 1
        # one instance, finished approved, two approved tasks
        inst = db.query(ApprovalInstance).filter(
            ApprovalInstance.biz_target_type == "submission", ApprovalInstance.biz_target_id == sub.id).one()
        assert inst.status == "approved" and inst.total_nodes == 2
    finally:
        db.close()


def test_decide_fill_approval_enforces_node_approver(tmp_path):
    from test_p3_approval_review import _env, _form_and_task
    from app.services.form_fill import FormFillError, create_form_submission, decide_fill_approval

    db, project, folder, table, _bdb, users = _env(tmp_path)
    try:
        _form, task = _form_and_task(db, project, folder, table, users)
        # node restricts to a user who is NOT the reviewer
        _flow(db, "fill_writeback", [{"source": "specified_user", "value": ["99999"]}], is_default=1)
        sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                     data={"report_date": "2026-06-07", "amount": 5}, submit=True)
        # reviewer HOLDS folder 'approve' but is NOT the node's designated approver -> 403, submission untouched
        with pytest.raises(FormFillError) as ei:
            decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        assert ei.value.status_code == 403
        assert db.get(FormSubmission, sub.id).status == "submitted"
    finally:
        db.close()
