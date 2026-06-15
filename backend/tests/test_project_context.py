"""Project compatibility layer coverage."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import ProjectFolder, ProjectResourceBinding
from app.services.project_context import (
    DEFAULT_FOLDER_PATH,
    DEFAULT_PROJECT_CODE,
    DEFAULT_PROJECT_ID,
    ensure_default_project,
    run_project_compat_migration,
)


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_ensure_default_project_creates_root_folder():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            db.commit()

            assert project.project_code == DEFAULT_PROJECT_CODE
            folder = db.query(ProjectFolder).filter(
                ProjectFolder.project_id == project.id,
                ProjectFolder.path == DEFAULT_FOLDER_PATH,
            ).one()
            assert folder.folder_name == "默认目录"
        finally:
            db.close()


def test_project_compat_migration_backfills_legacy_tables_and_bindings():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "legacy.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE project_space (
                    id INTEGER PRIMARY KEY,
                    project_code TEXT UNIQUE,
                    project_name TEXT,
                    project_type TEXT,
                    status TEXT,
                    owner_user TEXT,
                    default_datasource_id INTEGER,
                    remark TEXT,
                    created_by TEXT,
                    created_at TEXT,
                    updated_by TEXT,
                    updated_at TEXT,
                    is_deleted INTEGER
                );
                CREATE TABLE project_folder (
                    id INTEGER PRIMARY KEY,
                    project_id INTEGER,
                    parent_id INTEGER,
                    folder_name TEXT,
                    folder_type TEXT,
                    path TEXT,
                    sort_no INTEGER,
                    remark TEXT,
                    created_by TEXT,
                    created_at TEXT,
                    updated_by TEXT,
                    updated_at TEXT,
                    is_deleted INTEGER,
                    UNIQUE(project_id, path)
                );
                CREATE TABLE project_resource_binding (
                    id INTEGER PRIMARY KEY,
                    project_id INTEGER,
                    folder_id INTEGER,
                    resource_type TEXT,
                    resource_id INTEGER,
                    display_name TEXT,
                    sort_no INTEGER,
                    created_by TEXT,
                    created_at TEXT,
                    updated_by TEXT,
                    updated_at TEXT,
                    is_deleted INTEGER,
                    UNIQUE(project_id, resource_type, resource_id)
                );
                CREATE TABLE datasource_config (
                    id INTEGER PRIMARY KEY,
                    datasource_name TEXT,
                    is_deleted INTEGER DEFAULT 0
                );
                CREATE TABLE table_config (
                    id INTEGER PRIMARY KEY,
                    datasource_id INTEGER,
                    table_alias TEXT,
                    is_deleted INTEGER DEFAULT 0
                );
                CREATE TABLE data_scene_snapshot (
                    id INTEGER PRIMARY KEY,
                    scene_name TEXT,
                    is_deleted INTEGER DEFAULT 0
                );
                CREATE TABLE table_backup_version (
                    id INTEGER PRIMARY KEY,
                    backup_version_no TEXT,
                    is_deleted INTEGER DEFAULT 0
                );
                INSERT INTO datasource_config (id, datasource_name) VALUES (10, '政企演示库');
                INSERT INTO table_config (id, datasource_id, table_alias) VALUES (20, 10, '接待指标');
                INSERT INTO data_scene_snapshot (id, scene_name) VALUES (30, '六月参观版本');
                INSERT INTO table_backup_version (id, backup_version_no) VALUES (40, 'BK_DEMO');
                """
            )
            conn.commit()
        finally:
            conn.close()

        run_project_compat_migration(str(db_path))

        conn = sqlite3.connect(db_path)
        try:
            for table_name in (
                "datasource_config",
                "table_config",
                "data_scene_snapshot",
                "table_backup_version",
            ):
                cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
                assert "project_id" in cols
                project_id = conn.execute(f"SELECT project_id FROM {table_name} LIMIT 1").fetchone()[0]
                assert project_id == DEFAULT_PROJECT_ID

            default_project = conn.execute(
                "SELECT id FROM project_space WHERE project_code = ?",
                (DEFAULT_PROJECT_CODE,),
            ).fetchone()
            assert default_project == (DEFAULT_PROJECT_ID,)

            permission_cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(project_folder_permission)").fetchall()
            }
            assert {"project_id", "folder_id", "subject_type", "subject_id", "actions_json"}.issubset(permission_cols)

            bindings = {
                (row[0], row[1], row[2])
                for row in conn.execute(
                    "SELECT resource_type, resource_id, display_name FROM project_resource_binding"
                ).fetchall()
            }
            assert ("datasource", 10, "政企演示库") in bindings
            assert ("table_config", 20, "接待指标") in bindings
            assert ("scene", 30, "六月参观版本") in bindings
            assert ("backup_version", 40, "BK_DEMO") in bindings
        finally:
            conn.close()
