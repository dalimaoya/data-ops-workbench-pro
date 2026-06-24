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
    ApprovalFlow, ApprovalFlowEdge, ApprovalFlowNode, ApprovalInstance, ApprovalTask,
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
        mode = "any" if isinstance(spec, str) else (spec.get("mode") or "any")
        rej = "to_initiator" if isinstance(spec, str) else (spec.get("reject") or "to_initiator")
        db.add(ApprovalFlowNode(flow_id=f.id, node_name=f"n{i}", seq=i, approver_source=src,
                                approver_value_json=json.dumps(val) if val else None,
                                multi_mode=mode, reject_strategy=rej, created_by="admin", updated_by="admin"))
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


def _graph_flow(db, biz_type, nodes, edges, *, is_default=1):
    """nodes: [{key, type?, source?, value?, mode?}]; edges: [{source, target, cond?, sort_no?}]."""
    f = ApprovalFlow(flow_name="g", biz_type=biz_type, scope_type="global", status="enabled",
                     is_default=is_default, created_by="admin", updated_by="admin")
    db.add(f)
    db.flush()
    for i, n in enumerate(nodes):
        db.add(ApprovalFlowNode(
            flow_id=f.id, node_name=n.get("name", n["key"]), seq=i, node_key=n["key"],
            node_type=n.get("type", "approval"), approver_source=n.get("source", "folder_approve"),
            approver_value_json=json.dumps(n["value"]) if n.get("value") else None,
            multi_mode=n.get("mode", "any"), reject_strategy=n.get("reject", "to_initiator"),
            created_by="admin", updated_by="admin"))
    for e in edges:
        db.add(ApprovalFlowEdge(
            flow_id=f.id, source_node_key=e["source"], target_node_key=e["target"],
            condition_json=json.dumps(e["cond"]) if e.get("cond") else None,
            sort_no=e.get("sort_no", 0), created_by="admin", updated_by="admin"))
    db.flush()
    return f


def _submission(db, data, *, sid=1, submitter="filler"):
    sub = FormSubmission(id=sid, project_id=1, task_id=1, form_id=1, folder_id=1,
                         submission_code=f"SUB{sid}", submitter_user=submitter, status="submitted",
                         data_json=json.dumps(data), created_by=submitter, updated_by=submitter)
    db.add(sub)
    db.flush()
    return sub


def test_engine_condition_routes_by_context(tmp_path):
    db = _db(tmp_path)
    try:
        # cond: amount>100 → high ; default → low
        _graph_flow(db, "fill_writeback",
            nodes=[{"key": "c", "type": "condition"},
                   {"key": "high", "source": "specified_user", "value": ["2"]},
                   {"key": "low", "source": "specified_user", "value": ["3"]},
                   {"key": "__end__", "type": "end"}],
            edges=[{"source": "c", "target": "high", "cond": {"op": "and", "rules": [{"var": "amount", "cmp": "gt", "value": 100}]}, "sort_no": 0},
                   {"source": "c", "target": "low", "sort_no": 1},
                   {"source": "high", "target": "__end__"},
                   {"source": "low", "target": "__end__"}])
        hi = _submission(db, {"amount": "200"}, sid=1)
        inst_hi = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                        target_id=hi.id, project_id=1, initiator="filler")
        assert approval_engine.active_node_keys(inst_hi) == ["high"]
        lo = _submission(db, {"amount": "50"}, sid=2)
        inst_lo = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                        target_id=lo.id, project_id=1, initiator="filler")
        assert approval_engine.active_node_keys(inst_lo) == ["low"]
    finally:
        db.close()


def test_engine_condition_no_match_no_default_fails_closed(tmp_path):
    db = _db(tmp_path)
    try:
        _graph_flow(db, "fill_writeback",
            nodes=[{"key": "c", "type": "condition"},
                   {"key": "a", "source": "specified_user", "value": ["2"]},
                   {"key": "__end__", "type": "end"}],
            edges=[{"source": "c", "target": "a", "cond": {"op": "and", "rules": [{"var": "amount", "cmp": "gt", "value": 100}]}},
                   {"source": "a", "target": "__end__"}])
        sub = _submission(db, {"amount": "50"}, sid=1)  # matches nothing, no default
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        # fail-closed: token absorbed, no active approval node, instance stays running (NEVER auto-approved)
        assert approval_engine.active_node_keys(inst) == [] and inst.status == "running"
    finally:
        db.close()


def _diamond(db):
    """fork → A(user 2), B(user 3) → join → end。"""
    _graph_flow(db, "fill_writeback",
        nodes=[{"key": "f", "type": "parallel_fork"},
               {"key": "A", "source": "specified_user", "value": ["2"]},
               {"key": "B", "source": "specified_user", "value": ["3"]},
               {"key": "j", "type": "parallel_join"},
               {"key": "__end__", "type": "end"}],
        edges=[{"source": "f", "target": "A"}, {"source": "f", "target": "B"},
               {"source": "A", "target": "j"}, {"source": "B", "target": "j"},
               {"source": "j", "target": "__end__"}])


def test_engine_parallel_fork_join(tmp_path):
    db = _db(tmp_path)
    try:
        _diamond(db)
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        assert sorted(approval_engine.active_node_keys(inst)) == ["A", "B"]  # both branches active
        # approve A only → join NOT satisfied → instance stays running (the premature-approve guard)
        r1 = approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "u2"))
        db.flush()
        assert not r1.terminal and inst.status == "running"
        assert approval_engine.active_node_keys(inst) == ["B"]
        # approve B → join fires (both predecessors arrived) → end → approved
        r2 = approval_engine.advance(db, instance=inst, action="approve", user=_user(3, "u3"))
        db.flush()
        assert r2.terminal and inst.status == "approved"
    finally:
        db.close()


def test_engine_parallel_locates_actor_to_authorized_branch(tmp_path):
    """并行歧义消解:每个分支审批人被定位到【自己有权】的分支,而非排序在前的分支。
    否则 B 的审批人(user3)会被定位到 A → decide 鉴权 403 → 分支审批人互相锁死。"""
    db = _db(tmp_path)
    try:
        _diamond(db)  # fork → A(user2), B(user3) → join → end,两分支通用待办(assignee 空)
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        assert sorted(approval_engine.active_node_keys(inst)) == ["A", "B"]
        _t3, node3 = approval_engine.locate_actor_node(db, instance=inst, user=_user(3, "u3"))
        assert node3 is not None and node3["node_key"] == "B"  # 不是排序在前的 A
        _t2, node2 = approval_engine.locate_actor_node(db, instance=inst, user=_user(2, "u2"))
        assert node2 is not None and node2["node_key"] == "A"
        # 各自只对自己分支有权(防越权)
        assert approval_engine.actor_authorized(db, instance=inst, user=_user(3, "u3"), node=node3)
        assert not approval_engine.actor_authorized(db, instance=inst, user=_user(3, "u3"), node=node2)
    finally:
        db.close()


def test_engine_return_to_prev_bounces_to_previous_node(tmp_path):
    """reject_strategy='to_prev':二级节点退回 → 非终态回弹到一级节点重开,实例保持 running。
    首节点退回(无前驱)→ 退化为终态退回发起人。"""
    db = _db(tmp_path)
    try:
        # A(user2) → B(user3, to_prev) → end
        _graph_flow(db, "fill_writeback",
            nodes=[{"key": "A", "source": "specified_user", "value": ["2"]},
                   {"key": "B", "source": "specified_user", "value": ["3"], "reject": "to_prev"},
                   {"key": "__end__", "type": "end"}],
            edges=[{"source": "A", "target": "B"}, {"source": "B", "target": "__end__"}])
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "u2"))  # A 过 → 到 B
        db.flush()
        assert approval_engine.active_node_keys(inst) == ["B"]
        # B 退回(to_prev)→ 非终态,回弹到 A 重开
        res = approval_engine.advance(db, instance=inst, action="return", user=_user(3, "u3"), comment="改一下")
        db.flush()
        assert not res.terminal and inst.status == "running"
        assert approval_engine.active_node_keys(inst) == ["A"]  # 回到一级节点
        # A 重新有 pending 待办(老的 approved + 新的 pending 各一条)
        a_tasks = sorted(t.status for t in db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == inst.id, ApprovalTask.node_key == "A").all())
        assert a_tasks == ["approved", "pending"]
        # A 再过 → 又到 B → B 这次通过 → approved
        approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "u2"))
        db.flush()
        assert approval_engine.active_node_keys(inst) == ["B"]
        r2 = approval_engine.advance(db, instance=inst, action="approve", user=_user(3, "u3"))
        db.flush()
        assert r2.terminal and inst.status == "approved"
    finally:
        db.close()


def test_engine_return_to_prev_at_first_node_is_terminal(tmp_path):
    """to_prev 在首节点(无 approval 前驱)→ 退化为终态退回(不能凭空回弹)。"""
    db = _db(tmp_path)
    try:
        _graph_flow(db, "fill_writeback",
            nodes=[{"key": "A", "source": "specified_user", "value": ["2"], "reject": "to_prev"},
                   {"key": "__end__", "type": "end"}],
            edges=[{"source": "A", "target": "__end__"}])
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        res = approval_engine.advance(db, instance=inst, action="return", user=_user(2, "u2"))
        db.flush()
        assert res.terminal and inst.status == "returned"
    finally:
        db.close()


def test_engine_parallel_return_one_branch_ends_instance(tmp_path):
    db = _db(tmp_path)
    try:
        _diamond(db)
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        # return on branch A → whole instance returned, B's pending task skipped
        res = approval_engine.advance(db, instance=inst, action="return", user=_user(2, "u2"), comment="问题")
        db.flush()
        assert res.terminal and inst.status == "returned"
        statuses = sorted(t.status for t in db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id).all())
        assert statuses == ["returned", "skipped"]
    finally:
        db.close()


def test_engine_parallel_with_countersign_branch(tmp_path):
    db = _db(tmp_path)
    try:
        # 会签节点 A(user 2+3 全签) 与单签 B(user 4) 并行,scoped by node_key 互不串扰
        _graph_flow(db, "fill_writeback",
            nodes=[{"key": "f", "type": "parallel_fork"},
                   {"key": "A", "source": "specified_user", "value": ["2", "3"], "mode": "all"},
                   {"key": "B", "source": "specified_user", "value": ["4"]},
                   {"key": "j", "type": "parallel_join"},
                   {"key": "__end__", "type": "end"}],
            edges=[{"source": "f", "target": "A"}, {"source": "f", "target": "B"},
                   {"source": "A", "target": "j"}, {"source": "B", "target": "j"},
                   {"source": "j", "target": "__end__"}])
        sub = _submission(db, {}, sid=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=sub.id, project_id=1, initiator="filler")
        approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "u2"))  # A half-signed
        db.flush()
        assert inst.status == "running" and "A" in approval_engine.active_node_keys(inst)
        approval_engine.advance(db, instance=inst, action="approve", user=_user(4, "u4"))  # B done
        db.flush()
        assert inst.status == "running"  # A still needs user 3
        approval_engine.advance(db, instance=inst, action="approve", user=_user(3, "u3"))  # A fully signed → join → end
        db.flush()
        assert inst.status == "approved"
    finally:
        db.close()


def test_resolve_flow_defaults_to_builtin_single_node(tmp_path):
    db = _db(tmp_path)
    try:
        flow_id, nodes, _edges = approval_engine.resolve_flow(db, biz_type="fill_writeback")
        assert flow_id is None
        approvals = [n for n in nodes if n["node_type"] == "approval"]
        assert len(approvals) == 1 and approvals[0]["approver_source"] == "folder_approve"
        assert any(n["node_type"] == "end" for n in nodes)  # implicit __end__ appended
    finally:
        db.close()


def test_resolve_flow_prefers_scoped_then_default(tmp_path):
    db = _db(tmp_path)
    try:
        default = _flow(db, "fill_writeback", ["role"], is_default=1)
        scoped = _flow(db, "fill_writeback", ["dept_leader", "role"], is_default=0, scope_type="form", scope_id=7)
        fid, nodes, _ = approval_engine.resolve_flow(db, biz_type="fill_writeback", scope_form_id=7)
        assert fid == scoped.id and sum(1 for n in nodes if n["node_type"] == "approval") == 2
        fid2, nodes2, _ = approval_engine.resolve_flow(db, biz_type="fill_writeback", scope_form_id=999)
        assert fid2 == default.id and sum(1 for n in nodes2 if n["node_type"] == "approval") == 1
    finally:
        db.close()


def test_engine_single_node_approve_is_terminal(tmp_path):
    db = _db(tmp_path)
    try:
        inst = approval_engine.start_instance(db, biz_type="fill_writeback", target_type="submission",
                                              target_id=1, project_id=1, initiator="filler")
        assert inst.total_nodes == 1 and inst.status == "running"
        res = approval_engine.advance(db, instance=inst, action="approve", user=_user(1, "reviewer"))
        db.flush()  # advance defers final flush to the caller; force it for the SQL count below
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
        r1 = approval_engine.advance(db, instance=inst, action="approve", user=_user(1, "leader"))
        assert not r1.terminal and inst.status == "running" and inst.current_seq == 1
        # get_or_start returns the SAME live instance, not a new one
        again = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                      target_id=1, project_id=1, initiator="filler")
        assert again.id == inst.id
        r2 = approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "director"))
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
        res = approval_engine.advance(db, instance=inst, action="return", user=_user(1, "leader"), comment="补充材料")
        assert res.terminal and res.decision == "return" and inst.status == "returned"
    finally:
        db.close()


def test_engine_countersign_all_must_approve(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "fill_writeback", [{"source": "specified_user", "value": ["2", "3"], "mode": "all"}], is_default=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=1, project_id=1, initiator="filler")
        # 会签:开了 2 条待办(分别指派给 user 2 / 3)
        pend = db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id, ApprovalTask.status == "pending").all()
        assert sorted(t.assignee_user_id for t in pend) == [2, 3]
        # user 2 approve → 仍 running(还差 user 3)
        r1 = approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "u2"))
        db.flush()
        assert not r1.terminal and inst.status == "running"
        # user 3 approve → 全签完 → 终态 approved
        r2 = approval_engine.advance(db, instance=inst, action="approve", user=_user(3, "u3"))
        db.flush()
        assert r2.terminal and inst.status == "approved"
        assert db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == inst.id, ApprovalTask.status == "approved").count() == 2
    finally:
        db.close()


def test_engine_countersign_any_return_ends_node(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "fill_writeback", [{"source": "specified_user", "value": ["2", "3"], "mode": "all"}], is_default=1)
        inst = approval_engine.get_or_start_instance(db, biz_type="fill_writeback", target_type="submission",
                                                     target_id=2, project_id=1, initiator="filler")
        # user 2 退回 → 整节点终态 returned,user 3 的待办置 skipped
        res = approval_engine.advance(db, instance=inst, action="return", user=_user(2, "u2"), comment="数值存疑")
        db.flush()
        assert res.terminal and inst.status == "returned"
        statuses = sorted(t.status for t in db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id).all())
        assert statuses == ["returned", "skipped"]
    finally:
        db.close()


def test_resolve_flow_two_defaults_picks_latest(tmp_path):
    db = _db(tmp_path)
    try:
        _flow(db, "generic", ["role"], is_default=1)
        f2 = _flow(db, "generic", ["dept_leader"], is_default=1)  # DB-direct style: two defaults coexist
        fid, _nodes, _edges = approval_engine.resolve_flow(db, biz_type="generic")
        assert fid == f2.id  # latest (max id) wins deterministically, never order-dependent
    finally:
        db.close()


def test_engine_advance_on_terminal_instance_is_noop(tmp_path):
    db = _db(tmp_path)
    try:
        inst = approval_engine.start_instance(db, biz_type="generic", target_type="submission",
                                              target_id=9, project_id=1, initiator="filler")
        approval_engine.advance(db, instance=inst, action="approve", user=_user(1, "r"))  # terminal approved
        db.flush()
        before = db.query(ApprovalTask).filter(ApprovalTask.instance_id == inst.id).count()
        # advancing an already-terminal instance is an idempotent no-op (no re-open, no re-stamp)
        res = approval_engine.advance(db, instance=inst, action="approve", user=_user(2, "r2"))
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


def test_decide_fill_approval_to_prev_keeps_submitted(tmp_path):
    """to_prev 经 decide_fill_approval 全链路:二级退回 → submission 保持 submitted(回弹非终态),
    审批记录保持 pending;再次走完 → approved。"""
    from test_p3_approval_review import _env, _form_and_task
    from app.services.form_fill import create_form_submission, decide_fill_approval

    db, project, folder, table, _bdb, users = _env(tmp_path)
    try:
        _form, task = _form_and_task(db, project, folder, table, users)
        rid = str(users["reviewer"].id)
        # 二级流:node2 = to_prev;两节点都是 reviewer
        _flow(db, "fill_writeback",
              [{"source": "specified_user", "value": [rid]},
               {"source": "specified_user", "value": [rid], "reject": "to_prev"}],
              is_default=1)
        sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                     data={"report_date": "2026-06-07", "amount": 18}, submit=True)
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")  # 过一级
        assert db.get(FormSubmission, sub.id).status == "submitted"
        # 二级退回(to_prev)→ submission 仍 submitted(回弹,不是 returned),记录仍 pending
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="return", comment="退回改")
        assert db.get(FormSubmission, sub.id).status == "submitted"
        assert db.query(FormApprovalRecord).filter(
            FormApprovalRecord.target_id == sub.id, FormApprovalRecord.status == "pending").count() == 1
        inst = db.query(ApprovalInstance).filter(ApprovalInstance.biz_target_id == sub.id).one()
        assert inst.status == "running"
        # 再次走完两级 → approved
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        assert db.get(FormSubmission, sub.id).status == "approved"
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


def test_decide_fill_approval_countersign_through_engine(tmp_path):
    from test_p3_approval_review import _env, _form_and_task
    from app.services.form_fill import create_form_submission, decide_fill_approval

    db, project, folder, table, _bdb, users = _env(tmp_path)
    try:
        _form, task = _form_and_task(db, project, folder, table, users)
        # 会签:reviewer(203) 与 manager(201) 都要签。manager 只有 manage_form、无 folder approve,
        # 验证配置节点改用 actor_authorized 鉴权(指定签字人不再被 folder 门挡)。
        rid, mid = str(users["reviewer"].id), str(users["manager"].id)
        _flow(db, "fill_writeback", [{"source": "specified_user", "value": [rid, mid], "mode": "all"}], is_default=1)
        sub = create_form_submission(db, user=users["filler"], task_id=task.id, folder_id=folder.id,
                                     data={"report_date": "2026-06-07", "amount": 8}, submit=True)
        assert sub.status == "submitted"
        # reviewer 签 → 仍 submitted(还差 manager)
        decide_fill_approval(db, user=users["reviewer"], submission_id=sub.id, action="approve")
        assert db.get(FormSubmission, sub.id).status == "submitted"
        # manager 签(指定签字人,虽无 folder approve)→ 全签完 → approved
        decide_fill_approval(db, user=users["manager"], submission_id=sub.id, action="approve")
        assert db.get(FormSubmission, sub.id).status == "approved"
    finally:
        db.close()
