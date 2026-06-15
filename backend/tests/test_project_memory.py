"""Project memory service coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import ProjectFolder, UserAccount
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_memory import (
    build_project_memory_context,
    create_project_memory_entry,
    ensure_project_memory_permission,
    find_project_memory_match,
    list_project_memory_entries,
    project_memory_to_recommendation,
    update_project_memory_entry,
    upsert_project_memory_entry,
)
from app.services.project_permissions import upsert_folder_permission


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_project_memory_crud_and_context():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            folder = ensure_project_root_folder(db, project.id)
            db.commit()

            entry = create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="xzqhdm",
                value="行政区划代码",
                aliases=["区划代码", "行政代码"],
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            db.commit()

            listed = list_project_memory_entries(
                db,
                project_id=project.id,
                memory_type="field_alias",
                keyword="区划",
                page=1,
                page_size=20,
            )
            assert listed["total"] == 1
            assert listed["items"][0]["key"] == "xzqhdm"
            assert "区划代码" in listed["items"][0]["aliases"]

            update_project_memory_entry(
                db,
                entry_id=entry.id,
                project_id=project.id,
                folder_id=None,
                memory_type=None,
                key=None,
                value="行政区划编码",
                aliases=["行政代码"],
                source_type=None,
                confidence=0.95,
                status=None,
                remark="人工确认",
                operator="admin",
            )
            db.commit()
            assert entry.folder_id == folder.id

            context = build_project_memory_context(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_types=["field_alias"],
                limit=10,
            )
            assert context["items"][0]["value"] == "行政区划编码"
            assert "[字段别名] xzqhdm => 行政区划编码" in context["context_text"]

            matched = find_project_memory_match(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="xzqhdm",
            )
            assert matched["value"] == "行政区划编码"

            value_matched = find_project_memory_match(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="行政区划编码",
                include_value=True,
            )
            assert value_matched["id"] == entry.id

            alias_matched = find_project_memory_match(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="行政代码",
            )
            assert alias_matched["id"] == entry.id

            recommendation = project_memory_to_recommendation(matched)
            assert recommendation["property"] == "display_name"
            assert recommendation["source"] == "project_memory"
            assert recommendation["value"] == "行政区划编码"

            update_project_memory_entry(
                db,
                entry_id=entry.id,
                project_id=project.id,
                folder_id=None,
                folder_id_provided=True,
                memory_type=None,
                key=None,
                value=None,
                aliases=None,
                source_type=None,
                confidence=None,
                status=None,
                remark="项目级记忆",
                operator="admin",
            )
            db.commit()
            assert entry.folder_id is None
        finally:
            db.close()


def test_project_memory_upsert_keeps_manual_memory():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            folder = ensure_project_root_folder(db, project.id)
            db.commit()

            row, created, action = upsert_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="dept_code",
                value="部门编码",
                source_type="accepted_ai",
                confidence=0.88,
                status="confirmed",
                operator="operator",
            )
            db.commit()
            assert created is True
            assert action == "created"
            assert row.memory_value == "部门编码"

            updated, created, action = upsert_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="dept_code",
                value="部门代码",
                source_type="accepted_ai",
                confidence=0.95,
                status="confirmed",
                operator="operator",
            )
            db.commit()
            assert created is False
            assert action == "updated"
            assert updated.id == row.id
            assert updated.memory_value == "部门代码"

            manual = create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="org_code",
                value="组织编码",
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            db.commit()

            kept, created, action = upsert_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="org_code",
                value="机构代码",
                source_type="accepted_ai",
                confidence=0.9,
                status="confirmed",
                operator="operator",
            )
            db.commit()
            assert created is False
            assert action == "kept_manual"
            assert kept.id == manual.id
            assert kept.memory_value == "组织编码"
        finally:
            db.close()


def test_project_memory_read_side_respects_folder_manage_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            folder_a = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="住建局",
                folder_type="data",
                path="/住建局",
            )
            folder_b = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="城管局",
                folder_type="data",
                path="/城管局",
            )
            user = UserAccount(id=301, username="memory_ops", password_hash="x", role="operator", status="enabled")
            db.add_all([folder_a, folder_b, user])
            db.flush()

            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=None,
                memory_type="business_term",
                key="通用口径",
                value="项目级通用解释",
                status="confirmed",
                operator="admin",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                memory_type="field_alias",
                key="a_code",
                value="住建编码",
                status="confirmed",
                operator="admin",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder_b.id,
                memory_type="field_alias",
                key="b_code",
                value="城管编码",
                status="confirmed",
                operator="admin",
            )
            db.commit()

            denied = list_project_memory_entries(
                db,
                project_id=project.id,
                page=1,
                page_size=20,
                user=user,
            )
            assert denied["total"] == 0

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["manage_memory"],
                operator="admin",
            )
            db.commit()

            listed = list_project_memory_entries(
                db,
                project_id=project.id,
                page=1,
                page_size=20,
                user=user,
            )
            assert {item["key"] for item in listed["items"]} == {"a_code"}

            folder_listed = list_project_memory_entries(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                page=1,
                page_size=20,
                user=user,
            )
            assert {item["key"] for item in folder_listed["items"]} == {"通用口径", "a_code"}

            context = build_project_memory_context(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                limit=20,
                user=user,
            )
            keys = {item["key"] for item in context["items"]}
            assert keys == {"通用口径", "a_code"}
            assert "b_code" not in context["context_text"]
        finally:
            db.close()


def test_project_memory_manage_permission_guard():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            user = UserAccount(id=302, username="memory_guard", password_hash="x", role="operator", status="enabled")
            db.add(user)
            db.commit()

            try:
                ensure_project_memory_permission(
                    db,
                    user=user,
                    project_id=project.id,
                    folder_id=root.id,
                )
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 403
            else:
                raise AssertionError("operator without manage_memory should be denied")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=root.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["manage_memory"],
                operator="admin",
            )
            db.commit()

            resolved_project_id, resolved_folder_id = ensure_project_memory_permission(
                db,
                user=user,
                project_id=project.id,
                folder_id=root.id,
            )
            assert resolved_project_id == project.id
            assert resolved_folder_id == root.id
        finally:
            db.close()


if __name__ == "__main__":
    test_project_memory_crud_and_context()
    test_project_memory_upsert_keeps_manual_memory()
    test_project_memory_read_side_respects_folder_manage_permission()
    test_project_memory_manage_permission_guard()
