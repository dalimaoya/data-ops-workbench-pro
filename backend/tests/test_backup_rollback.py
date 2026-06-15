"""Backup rollback preview and execution coverage."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldConfig,
    ProjectFolder,
    ProjectResourceBinding,
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    UserAccount,
    UserDatasourcePermission,
    WritebackLog,
)
from app.routers.backup_version import get_backup_version_detail, list_backup_versions
from app.services.backup_rollback import execute_backup_rollback, preview_backup_rollback
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _build_fixture(db, biz_db: Path):
    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE source_rows (id INTEGER PRIMARY KEY, name TEXT)")
    raw.execute("CREATE TABLE backup_rows (id INTEGER PRIMARY KEY, name TEXT)")
    raw.execute("INSERT INTO source_rows VALUES (1, 'current')")
    raw.executemany("INSERT INTO backup_rows VALUES (?, ?)", [(1, "backup"), (2, "backup-new")])
    raw.commit()
    raw.close()

    ds = DatasourceConfig(
        datasource_code="RB_SQLITE",
        datasource_name="Rollback SQLite",
        db_type="sqlite",
        host="",
        port=0,
        database_name="",
        schema_name=None,
        username="rollback",
        password_encrypted=encrypt_password(""),
        charset="utf8",
        status="enabled",
    )
    db.add(ds)
    db.flush()

    table = TableConfig(
        table_config_code="TC_ROLLBACK",
        datasource_id=ds.id,
        db_name=str(biz_db),
        schema_name=None,
        table_name="source_rows",
        table_alias="回退测试表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add(table)
    db.flush()
    db.add_all([
        FieldConfig(table_config_id=table.id, field_name="id", db_data_type="INTEGER", field_order_no=1, is_primary_key=1),
        FieldConfig(table_config_id=table.id, field_name="name", db_data_type="TEXT", field_order_no=2),
    ])

    backup = TableBackupVersion(
        backup_version_no="BK_ROLLBACK_TEST",
        table_config_id=table.id,
        datasource_id=ds.id,
        backup_table_name="backup_rows",
        source_table_name="source_rows",
        source_db_name=str(biz_db),
        source_schema_name=None,
        trigger_type="triggered_by_writeback",
        related_writeback_batch_no="WB_TEST",
        record_count=2,
        storage_status="valid",
        can_rollback=1,
        operator_user="admin",
    )
    db.add(backup)
    db.commit()
    return ds, table, backup


def _source_rows(biz_db: Path):
    raw = sqlite3.connect(biz_db)
    try:
        return raw.execute("SELECT id, name FROM source_rows ORDER BY id").fetchall()
    finally:
        raw.close()


def _admin_user() -> UserAccount:
    return UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")


def _operator_user() -> UserAccount:
    return UserAccount(id=202, username="rollback_ops", password_hash="x", role="operator", status="enabled")


def test_backup_rollback_preview_counts_current_and_backup_rows():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, backup = _build_fixture(db, biz_db)
            preview = preview_backup_rollback(
                backup_version=backup,
                table_config=table,
                datasource=ds,
            )

            assert preview.can_rollback is True
            assert preview.current_record_count == 1
            assert preview.backup_record_count == 2
            assert preview.warnings
            assert "行数会变化" in preview.warnings[0]
        finally:
            db.close()


def test_backup_rollback_restores_rows_and_records_trace():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            ds, table, backup = _build_fixture(db, biz_db)
            result = execute_backup_rollback(
                db,
                backup_version=backup,
                table_config=table,
                datasource=ds,
                operator_user="admin",
            )

            assert result.restored_record_count == 2
            assert _source_rows(biz_db) == [(1, "backup"), (2, "backup-new")]
            assert db.query(TableBackupVersion).filter(
                TableBackupVersion.trigger_type == "triggered_by_rollback",
            ).count() == 1
            assert db.query(WritebackLog).count() == 1
            assert db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "执行回退",
                SystemOperationLog.operation_status == "success",
            ).count() == 1
        finally:
            db.close()


def test_backup_version_list_filters_by_backup_version_no():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            _ds, _table, backup = _build_fixture(db, biz_db)
            db.add(TableBackupVersion(
                backup_version_no="BK_OTHER_VERSION",
                table_config_id=backup.table_config_id,
                datasource_id=backup.datasource_id,
                backup_table_name="backup_rows",
                source_table_name="source_rows",
                source_db_name=str(biz_db),
                trigger_type="triggered_by_writeback",
                related_writeback_batch_no="WB_OTHER",
                record_count=2,
                storage_status="valid",
                can_rollback=1,
                operator_user="admin",
            ))
            db.commit()

            result = list_backup_versions(
                backup_version_no="ROLLBACK_TEST",
                page=1,
                page_size=20,
                db=db,
                user=_admin_user(),
            )

            assert result["total"] == 1
            assert result["items"][0]["backup_version_no"] == "BK_ROLLBACK_TEST"
        finally:
            db.close()


def test_backup_version_read_requires_folder_view_permission():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        biz_db = tmp_path / "biz.db"
        db = _session_factory(tmp_path)()
        try:
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            folder = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="回退范围",
                folder_type="data",
                path="/回退范围",
            )
            user = _operator_user()
            db.add_all([folder, user])
            db.flush()
            ds, table, backup = _build_fixture(db, biz_db)
            table.project_id = project.id
            ds.project_id = project.id
            backup.project_id = project.id
            db.add(UserDatasourcePermission(user_id=user.id, datasource_id=ds.id))
            db.add(ProjectResourceBinding(
                project_id=project.id,
                folder_id=folder.id,
                resource_type="table_config",
                resource_id=table.id,
                display_name=table.table_alias,
            ))
            db.commit()

            hidden = list_backup_versions(
                project_id=project.id,
                page=1,
                page_size=20,
                db=db,
                user=user,
            )
            assert hidden["total"] == 0
            try:
                get_backup_version_detail(backup.id, db=db, user=user)
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("backup version detail should require folder view permission")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            visible = list_backup_versions(
                project_id=project.id,
                page=1,
                page_size=20,
                db=db,
                user=user,
            )
            assert visible["total"] == 1
            assert get_backup_version_detail(backup.id, db=db, user=user)["backup_version_no"] == backup.backup_version_no
        finally:
            db.close()


if __name__ == "__main__":
    test_backup_rollback_preview_counts_current_and_backup_rows()
    test_backup_rollback_restores_rows_and_records_trace()
    test_backup_version_list_filters_by_backup_version_no()
    test_backup_version_read_requires_folder_view_permission()
