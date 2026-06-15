"""Confirmed real-sample apply tool coverage."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    FieldConfig,
    ProjectFolder,
    ProjectFolderPermission,
    ProjectMemoryEntry,
    ProjectSpace,
    SystemOperationLog,
    TableConfig,
    UserAccount,
)
from tools.project_deliverable_apply_samples import (
    apply_samples,
    build_dry_run,
    rollback_samples,
)


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_minimal_platform(tmp_path: Path) -> None:
    db = _session_factory(tmp_path)()
    try:
        project = ProjectSpace(
            project_code="DEFAULT",
            project_name="默认项目",
            project_type="operations",
            status="enabled",
        )
        db.add(project)
        db.flush()
        db.add(ProjectFolder(
            project_id=project.id,
            folder_name="默认目录",
            folder_type="data",
            path="/",
        ))
        db.add(UserAccount(
            username="admin",
            password_hash="redacted",
            role="superadmin",
            status="enabled",
        ))
        table = TableConfig(
            project_id=project.id,
            table_config_code="TC_SAMPLE",
            datasource_id=1,
            table_name="indicator_report",
            table_alias="指标报送",
            primary_key_fields="id",
            status="enabled",
        )
        db.add(table)
        db.flush()
        db.add(FieldConfig(
            table_config_id=table.id,
            field_name="dept_code",
            field_alias="部门编码",
            db_data_type="varchar",
            field_order_no=1,
        ))
        db.commit()
    finally:
        db.close()


def test_dry_run_does_not_write_samples():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        result = build_dry_run(tmp_path / "platform.db")
        assert result["writes_database"] is False
        assert result["planned_folders"] == ["/住建局", "/城管局"]
        assert "codex_no_scope" in result["planned_users"]

        db = _session_factory(tmp_path)()
        try:
            assert db.query(UserAccount).filter(UserAccount.username.like("codex_%")).count() == 0
        finally:
            db.close()


def test_apply_samples_creates_confirmed_scope_and_keeps_passwords_out_of_docs():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        db_path = tmp_path / "platform.db"
        credentials_path = tmp_path / "ignored-credentials.json"

        result = apply_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=credentials_path,
        )

        assert result["writes_database"] is True
        assert Path(result["backup_path"]).exists()
        assert credentials_path.exists()
        credentials = json.loads(credentials_path.read_text(encoding="utf-8"))
        assert len(credentials["accounts"]) == 6
        assert not {
            "multi_folder",
            "non_superadmin_users",
            "folder_permissions",
            "project_memory",
        }.intersection(set(result["post_readiness"]["confirm_required_gaps"]))

        db = _session_factory(tmp_path)()
        try:
            assert db.query(ProjectFolder).filter(ProjectFolder.path == "/住建局", ProjectFolder.is_deleted == 0).count() == 1
            assert db.query(ProjectFolder).filter(ProjectFolder.path == "/城管局", ProjectFolder.is_deleted == 0).count() == 1
            assert db.query(UserAccount).filter(UserAccount.username.like("codex_%"), UserAccount.status == "enabled").count() == 6
            assert db.query(ProjectFolderPermission).filter(ProjectFolderPermission.is_deleted == 0).count() == 6
            assert db.query(ProjectMemoryEntry).filter(
                ProjectMemoryEntry.source_type == "manual",
                ProjectMemoryEntry.status == "confirmed",
                ProjectMemoryEntry.is_deleted == 0,
            ).count() == 3
            log_count = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "项目化验收样本",
            ).count()
            assert log_count >= 15
        finally:
            db.close()


def test_rollback_samples_disables_created_sample_boundary():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        db_path = tmp_path / "platform.db"

        apply_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )
        result = rollback_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
        )

        assert Path(result["backup_path"]).exists()
        assert len(result["users_disabled"]) == 6
        assert len(result["permissions_disabled"]) == 6
        assert len(result["folders_deleted"]) == 2
        assert len(result["project_memory_deleted"]) == 3
        assert {
            "multi_folder",
            "non_superadmin_users",
            "folder_permissions",
            "project_memory",
        }.issubset(set(result["post_readiness"]["confirm_required_gaps"]))

        db = _session_factory(tmp_path)()
        try:
            assert db.query(UserAccount).filter(UserAccount.username.like("codex_%"), UserAccount.status == "enabled").count() == 0
            assert db.query(ProjectFolderPermission).filter(ProjectFolderPermission.is_deleted == 0).count() == 0
            assert db.query(ProjectMemoryEntry).filter(ProjectMemoryEntry.is_deleted == 0).count() == 0
        finally:
            db.close()


if __name__ == "__main__":
    test_dry_run_does_not_write_samples()
    test_apply_samples_creates_confirmed_scope_and_keeps_passwords_out_of_docs()
    test_rollback_samples_disables_created_sample_boundary()
