"""Project folder permission service coverage."""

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
from app.services.project_permissions import (
    has_folder_permission,
    list_permitted_folder_ids,
    list_visible_folder_ids,
    resolve_user_folder_actions,
    upsert_folder_permission,
)


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_project(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    dept = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="住建局",
        folder_type="data",
        path="/住建局",
    )
    child = ProjectFolder(
        project_id=project.id,
        parent_id=None,
        folder_name="指标报送",
        folder_type="data",
        path="/住建局/指标报送",
    )
    sibling = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="城管局",
        folder_type="data",
        path="/城管局",
    )
    db.add_all([dept, child, sibling])
    db.flush()
    child.parent_id = dept.id
    db.add_all([
        UserAccount(id=101, username="ops", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=102, username="viewer", password_hash="x", role="viewer", status="enabled"),
        UserAccount(id=103, username="admin2", password_hash="x", role="admin", status="enabled"),
    ])
    db.commit()
    return project, dept, child, sibling


def test_folder_permission_inherits_to_children_and_respects_role_limit():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, dept, child, sibling = _seed_project(db)
            operator = db.query(UserAccount).filter(UserAccount.username == "ops").one()
            viewer = db.query(UserAccount).filter(UserAccount.username == "viewer").one()

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=dept.id,
                subject_type="role",
                subject_id="operator",
                actions=["view", "edit", "writeback", "rollback"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=child.id,
                subject_type="user",
                subject_id=str(viewer.id),
                actions=["view", "edit"],
                operator="admin",
            )
            db.commit()

            operator_actions = resolve_user_folder_actions(
                db,
                user=operator,
                project_id=project.id,
                folder_id=child.id,
            )
            assert {"view", "edit", "writeback"}.issubset(operator_actions)
            assert "rollback" not in operator_actions
            assert has_folder_permission(
                db,
                user=operator,
                project_id=project.id,
                folder_id=child.id,
                action="writeback",
            )
            assert not has_folder_permission(
                db,
                user=operator,
                project_id=project.id,
                folder_id=sibling.id,
                action="view",
            )

            viewer_actions = resolve_user_folder_actions(
                db,
                user=viewer,
                project_id=project.id,
                folder_id=child.id,
            )
            assert viewer_actions == {"view"}
        finally:
            db.close()


def test_list_visible_folder_ids_scopes_filler_to_granted_subtree():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, dept, child, sibling = _seed_project(db)
            root = db.query(ProjectFolder).filter(
                ProjectFolder.project_id == project.id,
                ProjectFolder.parent_id.is_(None),
            ).one()
            admin2 = db.query(UserAccount).filter(UserAccount.username == "admin2").one()
            filler = UserAccount(id=104, username="filler1", password_hash="x", role="filler", status="enabled")
            db.add(filler)
            db.commit()

            # Grant fill/submit ONLY (no 'view') on dept — must still count as visible,
            # which list_permitted_folder_ids(action='view') would wrongly miss.
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=dept.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions=["fill", "submit"],
                operator="admin",
            )
            db.commit()

            visible = set(list_visible_folder_ids(db, user=filler, project_id=project.id))
            # dept + its descendant child are visible; root and sibling are not
            assert visible == {dept.id, child.id}
            # the view-only helper would miss this fill/submit grant entirely
            assert list_permitted_folder_ids(db, user=filler, project_id=project.id, action="view") == []

            # admin sees every folder (no scoping)
            assert set(list_visible_folder_ids(db, user=admin2, project_id=project.id)) == {
                root.id, dept.id, child.id, sibling.id,
            }

            # a filler with no grant sees nothing
            filler2 = UserAccount(id=105, username="filler2", password_hash="x", role="filler", status="enabled")
            db.add(filler2)
            db.commit()
            assert list_visible_folder_ids(db, user=filler2, project_id=project.id) == []
        finally:
            db.close()


def test_permitted_folder_ids_include_descendants_only():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, dept, child, sibling = _seed_project(db)
            operator = db.query(UserAccount).filter(UserAccount.username == "ops").one()
            admin = db.query(UserAccount).filter(UserAccount.username == "admin2").one()

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=dept.id,
                subject_type="role",
                subject_id="operator",
                actions=["view"],
                operator="admin",
            )
            db.commit()

            visible = set(list_permitted_folder_ids(
                db,
                user=operator,
                project_id=project.id,
                action="view",
            ))
            assert dept.id in visible
            assert child.id in visible
            assert sibling.id not in visible

            admin_visible = set(list_permitted_folder_ids(
                db,
                user=admin,
                project_id=project.id,
                action="rollback",
            ))
            assert {dept.id, child.id, sibling.id}.issubset(admin_visible)
        finally:
            db.close()


if __name__ == "__main__":
    test_folder_permission_inherits_to_children_and_respects_role_limit()
    test_permitted_folder_ids_include_descendants_only()
