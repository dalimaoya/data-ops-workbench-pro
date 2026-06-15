"""Data scene read-side project folder permission coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    ProjectFolder,
    ProjectResourceBinding,
    TableConfig,
    UserAccount,
)
from app.services.data_scene_catalog import DataSceneCatalogError, get_data_scene_detail, list_data_scenes
from app.services.data_scene_lookup import DataSceneLookupError, assert_scene_table_action_allowed
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_scene(db):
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
    user = UserAccount(id=401, username="scene_ops", password_hash="x", role="operator", status="enabled")
    db.add_all([folder_a, folder_b, user])
    db.flush()

    datasource = DatasourceConfig(
        project_id=project.id,
        datasource_code="SCENE_PERM_SQLITE",
        datasource_name="Scene Permission SQLite",
        db_type="sqlite",
        host=":memory:",
        port=0,
        database_name=":memory:",
        username="ops",
        password_encrypted=encrypt_password(""),
        status="enabled",
    )
    db.add(datasource)
    db.flush()

    table_a = TableConfig(
        project_id=project.id,
        table_config_code="TC_SCENE_PERM_A",
        datasource_id=datasource.id,
        table_name="scene_table_a",
        table_alias="住建场景表",
        primary_key_fields="id",
        status="enabled",
    )
    table_b = TableConfig(
        project_id=project.id,
        table_config_code="TC_SCENE_PERM_B",
        datasource_id=datasource.id,
        table_name="scene_table_b",
        table_alias="城管场景表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add_all([table_a, table_b])
    db.flush()

    db.add_all([
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=folder_a.id,
            resource_type="table_config",
            resource_id=table_a.id,
            display_name=table_a.table_alias,
        ),
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=folder_b.id,
            resource_type="table_config",
            resource_id=table_b.id,
            display_name=table_b.table_alias,
        ),
    ])

    scene = DataSceneSnapshot(
        project_id=project.id,
        scene_no="SCENE_PERM_001",
        scene_name="权限场景",
        datasource_id=datasource.id,
        scope_type="selected",
        status="ready",
        table_count=2,
        total_row_count=30,
        operator_user="admin",
    )
    db.add(scene)
    db.flush()
    item_a = DataSceneSnapshotItem(
        scene_id=scene.id,
        table_config_id=table_a.id,
        datasource_id=datasource.id,
        source_table_name=table_a.table_name,
        snapshot_table_name="snapshot_a",
        scene_table_name="scene_a",
        record_count=10,
        copy_status="success",
    )
    item_b = DataSceneSnapshotItem(
        scene_id=scene.id,
        table_config_id=table_b.id,
        datasource_id=datasource.id,
        source_table_name=table_b.table_name,
        snapshot_table_name="snapshot_b",
        scene_table_name="scene_b",
        record_count=20,
        copy_status="success",
    )
    db.add_all([item_a, item_b])
    db.commit()
    return project, folder_a, user, scene, item_a, item_b


def test_data_scene_list_and_detail_only_show_authorized_items():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder_a, user, scene, item_a, item_b = _seed_scene(db)
            denied = list_data_scenes(
                db,
                project_id=project.id,
                datasource_id=None,
                status=None,
                keyword=None,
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
                actions=["view"],
                operator="admin",
            )
            db.commit()

            listed = list_data_scenes(
                db,
                project_id=project.id,
                datasource_id=None,
                status=None,
                keyword=None,
                page=1,
                page_size=20,
                user=user,
            )
            assert listed["total"] == 1
            assert listed["items"][0]["id"] == scene.id
            assert listed["items"][0]["table_count"] == 1
            assert listed["items"][0]["total_row_count"] == 10

            detail = get_data_scene_detail(db, scene.id, user=user)
            assert [item["id"] for item in detail["items"]] == [item_a.id]
            assert item_b.id not in {item["id"] for item in detail["items"]}
            assert detail["table_count"] == 1
            assert detail["total_row_count"] == 10
        finally:
            db.close()


def test_data_scene_detail_denies_when_no_scene_items_are_visible():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            _, _, user, scene, _, _ = _seed_scene(db)
            try:
                get_data_scene_detail(db, scene.id, user=user)
            except DataSceneCatalogError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("scene detail should be denied when no scene item is visible")
        finally:
            db.close()


def test_data_scene_actions_require_matching_folder_actions():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder_a, user, _scene, item_a, _item_b = _seed_scene(db)
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            assert_scene_table_action_allowed(
                db,
                user=user,
                project_id=project.id,
                table_config_id=item_a.table_config_id,
                action="view",
            )
            for action in ("edit", "restore_scene"):
                try:
                    assert_scene_table_action_allowed(
                        db,
                        user=user,
                        project_id=project.id,
                        table_config_id=item_a.table_config_id,
                        action=action,
                    )
                except DataSceneLookupError as exc:
                    assert exc.status_code == 403
                else:
                    raise AssertionError(f"view-only permission should not allow {action}")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view", "edit", "restore_scene"],
                operator="admin",
            )
            db.commit()
            assert_scene_table_action_allowed(
                db,
                user=user,
                project_id=project.id,
                table_config_id=item_a.table_config_id,
                action="edit",
            )
            try:
                assert_scene_table_action_allowed(
                    db,
                    user=user,
                    project_id=project.id,
                    table_config_id=item_a.table_config_id,
                    action="restore_scene",
                )
            except DataSceneLookupError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("operator role limit should still block restore_scene")
        finally:
            db.close()


if __name__ == "__main__":
    test_data_scene_list_and_detail_only_show_authorized_items()
    test_data_scene_detail_denies_when_no_scene_items_are_visible()
    test_data_scene_actions_require_matching_folder_actions()
