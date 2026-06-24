"""HTTP tests for the ApprovalFlow definition CRUD router — v6 审批管理 P2.1."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import ApprovalFlow, ApprovalFlowNode, UserAccount
from app.utils.auth import get_current_user


def _admin() -> UserAccount:
    return UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")


def _viewer() -> UserAccount:
    return UserAccount(id=9, username="viewer", password_hash="x", role="viewer", status="enabled")


@pytest.fixture()
def ctx(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    seed = Session()
    seed.add_all([
        UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled"),
        UserAccount(id=9, username="viewer", password_hash="x", role="viewer", status="enabled"),
    ])
    seed.commit()
    seed.close()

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


def _two_node_flow():
    return {
        "flow_name": "回写两级审批",
        "biz_type": "fill_writeback",
        "is_default": 1,
        "nodes": [
            {"node_name": "部门负责人审批", "approver_source": "dept_leader"},
            {"node_name": "局领导审批", "approver_source": "role", "approver_value": ["admin"], "multi_mode": "any"},
        ],
    }


def test_approval_flow_crud(ctx):
    c, _ = ctx
    r = c.post("/api/approval-flows", json=_two_node_flow())
    assert r.status_code == 200, r.text
    flow = r.json()
    assert flow["biz_type"] == "fill_writeback" and flow["is_default"] == 1
    assert flow["node_count"] == 2
    assert [n["node_name"] for n in flow["nodes"]] == ["部门负责人审批", "局领导审批"]
    assert flow["nodes"][0]["approver_source"] == "dept_leader"
    assert flow["nodes"][1]["approver_value"] == ["admin"]
    # seq is assigned by order
    assert [n["seq"] for n in flow["nodes"]] == [0, 1]

    fid = flow["id"]
    # get
    got = c.get(f"/api/approval-flows/{fid}").json()
    assert got["node_count"] == 2 and len(got["nodes"]) == 2
    # list (with node_count, filterable by biz_type)
    items = c.get("/api/approval-flows", params={"biz_type": "fill_writeback"}).json()["items"]
    assert any(f["id"] == fid and f["node_count"] == 2 for f in items)

    # update: rename + replace nodes with a single node
    r2 = c.put(f"/api/approval-flows/{fid}", json={"flow_name": "回写单级审批", "nodes": [
        {"node_name": "管理员审批", "approver_source": "specified_user", "approver_value": ["1"]},
    ]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["flow_name"] == "回写单级审批" and r2.json()["node_count"] == 1


def test_approval_flow_default_exclusive_per_biz_type(ctx):
    c, Session = ctx
    a = c.post("/api/approval-flows", json=_two_node_flow()).json()
    b = c.post("/api/approval-flows", json={**_two_node_flow(), "flow_name": "另一条默认流", "is_default": 1}).json()
    # both default for the same biz_type -> only the latest stays default
    s = Session()
    assert s.get(ApprovalFlow, a["id"]).is_default == 0
    assert s.get(ApprovalFlow, b["id"]).is_default == 1
    s.close()


def test_approval_flow_validation(ctx):
    c, _ = ctx
    # empty nodes
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": []}).status_code == 400
    # role node without approver_value
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": [
        {"node_name": "n", "approver_source": "role", "approver_value": []},
    ]}).status_code == 400
    # invalid biz_type
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "nope", "nodes": [
        {"node_name": "n", "approver_source": "initiator"},
    ]}).status_code == 400
    # whitespace name
    assert c.post("/api/approval-flows", json={"flow_name": "   ", "biz_type": "generic", "nodes": [
        {"node_name": "n", "approver_source": "initiator"},
    ]}).status_code == 400


def test_approval_flow_delete_cascades_nodes(ctx):
    c, Session = ctx
    fid = c.post("/api/approval-flows", json=_two_node_flow()).json()["id"]
    assert c.delete(f"/api/approval-flows/{fid}").status_code == 200
    # gone from list
    assert all(f["id"] != fid for f in c.get("/api/approval-flows").json()["items"])
    # nodes soft-deleted too
    s = Session()
    live_nodes = s.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == fid, ApprovalFlowNode.is_deleted == 0).count()
    assert live_nodes == 0
    s.close()


def test_approval_flow_write_requires_admin(ctx):
    c, _ = ctx
    app.dependency_overrides[get_current_user] = lambda: _viewer()
    try:
        assert c.post("/api/approval-flows", json=_two_node_flow()).status_code == 403
        assert c.get("/api/approval-flows").status_code == 200  # reads stay open
    finally:
        app.dependency_overrides[get_current_user] = lambda: _admin()


# ── P3.2 非线性图 CRUD ──

def test_approval_flow_graph_roundtrip(ctx):
    c, _ = ctx
    body = {
        "flow_name": "条件分流", "biz_type": "fill_writeback", "is_default": 1,
        "nodes": [
            {"node_name": "金额判断", "node_key": "c", "node_type": "condition"},
            {"node_name": "大额审批", "node_key": "hi", "approver_source": "role", "approver_value": ["admin"]},
            {"node_name": "小额审批", "node_key": "lo", "approver_source": "role", "approver_value": ["operator"]},
            {"node_name": "结束", "node_key": "end", "node_type": "end"},
        ],
        "edges": [
            {"source_node_key": "c", "target_node_key": "hi", "condition": {"op": "and", "rules": [{"var": "amount", "cmp": "gt", "value": 100}]}, "sort_no": 0},
            {"source_node_key": "c", "target_node_key": "lo", "sort_no": 1},
            {"source_node_key": "hi", "target_node_key": "end"},
            {"source_node_key": "lo", "target_node_key": "end"},
        ],
    }
    r = c.post("/api/approval-flows", json=body)
    assert r.status_code == 200, r.text
    got = c.get(f"/api/approval-flows/{r.json()['id']}").json()
    assert {n["node_key"]: n["node_type"] for n in got["nodes"]} == {"c": "condition", "hi": "approval", "lo": "approval", "end": "end"}
    assert len(got["edges"]) == 4
    cond_edge = next(e for e in got["edges"] if e["target_node_key"] == "hi")
    assert cond_edge["condition"]["rules"][0]["var"] == "amount"


def test_approval_flow_graph_validation(ctx):
    c, _ = ctx
    base = [
        {"node_name": "判断", "node_key": "c", "node_type": "condition"},
        {"node_name": "审批", "node_key": "a", "approver_source": "role", "approver_value": ["admin"]},
        {"node_name": "结束", "node_key": "end", "node_type": "end"},
    ]
    # dangling edge ref
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": base,
        "edges": [{"source_node_key": "c", "target_node_key": "ZZZ"}]}).status_code == 400
    # condition node without a default (unconditional) out-edge
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": base,
        "edges": [{"source_node_key": "c", "target_node_key": "a", "condition": {"op": "and", "rules": [{"var": "amount", "cmp": "gt", "value": 1}]}},
                  {"source_node_key": "a", "target_node_key": "end"}]}).status_code == 400
    # duplicate node_key
    dup = [{"node_name": "a", "node_key": "x", "approver_source": "role", "approver_value": ["admin"]},
           {"node_name": "b", "node_key": "x", "approver_source": "role", "approver_value": ["admin"]},
           {"node_name": "e", "node_key": "end", "node_type": "end"}]
    assert c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": dup,
        "edges": [{"source_node_key": "x", "target_node_key": "end"}]}).status_code == 400


def test_approval_flow_graph_structural_validation(ctx):
    """引擎容不下的结构必须保存期挡掉:自环/环/多入口/不可达/条件多默认。"""
    c, _ = ctx

    def post(nodes, edges):
        return c.post("/api/approval-flows", json={"flow_name": "x", "biz_type": "generic", "nodes": nodes, "edges": edges})

    appr = lambda k: {"node_name": k, "node_key": k, "approver_source": "role", "approver_value": ["admin"]}
    cond = lambda k: {"node_name": k, "node_key": k, "node_type": "condition"}
    end = {"node_name": "e", "node_key": "end", "node_type": "end"}

    # 自环(condition c→c)→ invalid_edge_ref
    assert post([appr("a"), cond("c"), end],
                [{"source_node_key": "a", "target_node_key": "c"}, {"source_node_key": "c", "target_node_key": "c"},
                 {"source_node_key": "c", "target_node_key": "end"}]).status_code == 400
    # 环(c1→c2→c1)→ cycle
    assert post([appr("a"), cond("c1"), cond("c2"), end],
                [{"source_node_key": "a", "target_node_key": "c1"},
                 {"source_node_key": "c1", "target_node_key": "c2"}, {"source_node_key": "c2", "target_node_key": "c1"}]).status_code == 400
    # 多入口(a、b 都无入边)→ no_entry
    assert post([appr("a"), appr("b"), end], [{"source_node_key": "a", "target_node_key": "end"}]).status_code == 400
    # 单入口但有不可达孤岛环(x⇄y 从入口不可达)→ unreachable_node
    assert post([appr("a"), appr("x"), appr("y"), end],
                [{"source_node_key": "a", "target_node_key": "end"},
                 {"source_node_key": "x", "target_node_key": "y"}, {"source_node_key": "y", "target_node_key": "x"}]).status_code == 400
    # 条件节点两条默认出边 → condition_needs_default(多默认=哑边)
    assert post([cond("c"), appr("a"), appr("b"), end],
                [{"source_node_key": "c", "target_node_key": "a"}, {"source_node_key": "c", "target_node_key": "b"},
                 {"source_node_key": "a", "target_node_key": "end"}, {"source_node_key": "b", "target_node_key": "end"}]).status_code == 400
    # 并行 join 内含 condition(c 可路由走 end → B 永不到达 j)→ join_unsatisfiable 死锁图
    fork = {"node_name": "f", "node_key": "f", "node_type": "parallel_fork"}
    join = {"node_name": "j", "node_key": "j", "node_type": "parallel_join"}
    assert post([fork, appr("a"), cond("c"), appr("b"), join, end],
                [{"source_node_key": "f", "target_node_key": "a"}, {"source_node_key": "f", "target_node_key": "c"},
                 {"source_node_key": "a", "target_node_key": "j"},
                 {"source_node_key": "c", "target_node_key": "b", "condition": {"op": "and", "rules": [{"var": "x", "cmp": "gt", "value": 1}]}},
                 {"source_node_key": "c", "target_node_key": "end"},
                 {"source_node_key": "b", "target_node_key": "j"}, {"source_node_key": "j", "target_node_key": "end"}]).status_code == 400


def test_approval_flow_parallel_diamond_saves(ctx):
    """正向:合法并行菱形(fork→A,B→join→end)必须能保存,校验不得误杀有效图。"""
    c, _ = ctx
    body = {
        "flow_name": "并行会签", "biz_type": "generic",
        "nodes": [
            {"node_name": "分叉", "node_key": "f", "node_type": "parallel_fork"},
            {"node_name": "财务", "node_key": "A", "approver_source": "role", "approver_value": ["admin"]},
            {"node_name": "法务", "node_key": "B", "approver_source": "role", "approver_value": ["operator"]},
            {"node_name": "合并", "node_key": "j", "node_type": "parallel_join"},
            {"node_name": "结束", "node_key": "end", "node_type": "end"},
        ],
        "edges": [
            {"source_node_key": "f", "target_node_key": "A"}, {"source_node_key": "f", "target_node_key": "B"},
            {"source_node_key": "A", "target_node_key": "j"}, {"source_node_key": "B", "target_node_key": "j"},
            {"source_node_key": "j", "target_node_key": "end"},
        ],
    }
    r = c.post("/api/approval-flows", json=body)
    assert r.status_code == 200, r.text
    got = c.get(f"/api/approval-flows/{r.json()['id']}").json()
    assert {n["node_key"]: n["node_type"] for n in got["nodes"]}["f"] == "parallel_fork"
    assert len(got["edges"]) == 5


def test_approval_flow_nodes_only_synthesizes_linear_edges(ctx):
    c, _ = ctx
    # nodes-only (no edges) = linear; GET synthesizes the n0→n1 chain (existing frontend payload keeps working)
    r = c.post("/api/approval-flows", json={"flow_name": "线性两级", "biz_type": "fill_writeback", "nodes": [
        {"node_name": "一级", "approver_source": "dept_leader"},
        {"node_name": "二级", "approver_source": "role", "approver_value": ["admin"]},
    ]})
    assert r.status_code == 200, r.text
    got = c.get(f"/api/approval-flows/{r.json()['id']}").json()
    assert [n["node_key"] for n in got["nodes"]] == ["n0", "n1"]
    assert got["edges"] == [{"id": None, "source_node_key": "n0", "target_node_key": "n1", "condition": None, "sort_no": 0}]
