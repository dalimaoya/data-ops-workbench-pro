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
