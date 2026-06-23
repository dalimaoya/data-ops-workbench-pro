"""HTTP tests for the Department (组织部门树) CRUD router — v6 审批管理 P1."""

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
from app.models import Department, UserAccount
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
        UserAccount(id=2, username="zhang", password_hash="x", role="operator", status="enabled", display_name="张三"),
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


def _names(items):
    return {d["dept_name"] for d in items}


def test_department_crud_tree(ctx):
    c, _ = ctx
    root = c.post("/api/departments", json={"dept_name": "市政府"})
    assert root.status_code == 200, root.text
    root = root.json()
    assert root["parent_id"] is None and root["dept_name"] == "市政府"

    fin = c.post("/api/departments", json={"dept_name": "财政局", "parent_id": root["id"]}).json()
    build = c.post("/api/departments", json={"dept_name": "住建局", "parent_id": root["id"]}).json()
    budget = c.post("/api/departments", json={"dept_name": "预算科", "parent_id": fin["id"]}).json()

    items = c.get("/api/departments").json()["items"]
    assert _names(items) == {"市政府", "财政局", "住建局", "预算科"}
    # child path is prefixed by parent path (materialized tree)
    assert budget["path"].startswith(fin["path"])

    # rename + set leader (existing user) + code
    r = c.put(f"/api/departments/{build['id']}",
              json={"dept_name": "城乡建设局", "dept_code": "JS", "leader_user_id": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dept_name"] == "城乡建设局" and body["dept_code"] == "JS"
    assert body["leader_user_id"] == 2 and body["leader_name"] == "张三"

    # clear leader via explicit null
    r = c.put(f"/api/departments/{build['id']}", json={"leader_user_id": None})
    assert r.status_code == 200 and r.json()["leader_user_id"] is None


def test_department_move_reparents_subtree(ctx):
    c, _ = ctx
    root = c.post("/api/departments", json={"dept_name": "市政府"}).json()
    fin = c.post("/api/departments", json={"dept_name": "财政局", "parent_id": root["id"]}).json()
    build = c.post("/api/departments", json={"dept_name": "住建局", "parent_id": root["id"]}).json()
    budget = c.post("/api/departments", json={"dept_name": "预算科", "parent_id": fin["id"]}).json()

    # move 财政局 (with its child 预算科) under 住建局
    r = c.post(f"/api/departments/{fin['id']}/move", json={"parent_id": build["id"]})
    assert r.status_code == 200, r.text
    moved = r.json()
    assert moved["parent_id"] == build["id"]
    assert moved["path"].startswith(build["path"])

    # the descendant's path was rewritten to sit under the new location too
    items = {d["id"]: d for d in c.get("/api/departments").json()["items"]}
    assert items[budget["id"]]["path"].startswith(moved["path"])
    assert items[budget["id"]]["parent_id"] == fin["id"]  # parent link unchanged, only path moved


def test_department_move_into_own_descendant_rejected(ctx):
    c, _ = ctx
    root = c.post("/api/departments", json={"dept_name": "市政府"}).json()
    child = c.post("/api/departments", json={"dept_name": "财政局", "parent_id": root["id"]}).json()
    # moving the root under its own child must be rejected (cycle guard)
    r = c.post(f"/api/departments/{root['id']}/move", json={"parent_id": child["id"]})
    assert r.status_code == 400, r.text


def test_department_move_to_top_level(ctx):
    c, _ = ctx
    root = c.post("/api/departments", json={"dept_name": "市政府"}).json()
    child = c.post("/api/departments", json={"dept_name": "财政局", "parent_id": root["id"]}).json()
    r = c.post(f"/api/departments/{child['id']}/move", json={"parent_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] is None


def test_department_delete_cascades_and_unassigns_members(ctx):
    c, Session = ctx
    root = c.post("/api/departments", json={"dept_name": "市政府"}).json()
    fin = c.post("/api/departments", json={"dept_name": "财政局", "parent_id": root["id"]}).json()
    budget = c.post("/api/departments", json={"dept_name": "预算科", "parent_id": fin["id"]}).json()

    # assign a member to the leaf department directly (no member-assign endpoint in P1)
    s = Session()
    s.get(UserAccount, 2).department_id = budget["id"]
    s.commit()
    s.close()

    # deleting 财政局 cascades to 预算科 and unassigns the member
    r = c.delete(f"/api/departments/{fin['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["deleted_department_count"] == 2

    items = _names(c.get("/api/departments").json()["items"])
    assert items == {"市政府"}  # only the untouched root remains

    s = Session()
    assert s.get(UserAccount, 2).department_id is None
    # soft-delete, not hard-delete
    assert s.query(Department).filter(Department.id == budget["id"]).first().is_deleted == 1
    s.close()


def test_department_create_normalizes_and_validates(ctx):
    c, _ = ctx
    # 纯空白名拒绝(create)
    assert c.post("/api/departments", json={"dept_name": "   "}).status_code == 400
    # parent_id=0 归一为顶层(parent_id null),不存悬挂的 0
    r = c.post("/api/departments", json={"dept_name": "顶级", "parent_id": 0})
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] is None
    # 纯空白编码 → null(与 update 一致)
    r2 = c.post("/api/departments", json={"dept_name": "有码", "dept_code": "   "})
    assert r2.json()["dept_code"] is None
    # 纯空白名拒绝(update)
    did = r.json()["id"]
    assert c.put(f"/api/departments/{did}", json={"dept_name": "  "}).status_code == 400


def test_department_leader_must_exist(ctx):
    c, _ = ctx
    r = c.post("/api/departments", json={"dept_name": "财政局", "leader_user_id": 99999})
    assert r.status_code == 400, r.text


def test_department_write_requires_admin(ctx):
    c, _ = ctx
    app.dependency_overrides[get_current_user] = lambda: _viewer()
    try:
        r = c.post("/api/departments", json={"dept_name": "X"})
        assert r.status_code == 403, r.text
        # reads stay open to any authenticated user
        assert c.get("/api/departments").status_code == 200
    finally:
        app.dependency_overrides[get_current_user] = lambda: _admin()
