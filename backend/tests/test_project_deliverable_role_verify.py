"""Real-sample role verification tool coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from sqlalchemy import text

from app.models import ProjectFolderPermission
from tools.project_deliverable_apply_samples import apply_samples
from tools.project_deliverable_role_verify import build_role_verification, render_markdown
from tests.test_project_deliverable_apply_samples import _seed_minimal_platform


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_role_verification_passes_after_confirmed_sample_apply():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        _seed_minimal_platform(tmp_path)
        apply_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )

        report = build_role_verification(db_path)
        assert report["status"] == "pass"
        assert report["writes_database"] is False
        assert report["failed"] == []
        by_key = {item["key"]: item for item in report["items"]}
        assert by_key["action_matrix"]["status"] == "pass"
        assert by_key["empty_scope"]["status"] == "pass"
        assert by_key["project_memory"]["status"] == "pass"
        markdown = render_markdown(report)
        assert "password_hash" not in markdown


def test_role_verification_fails_on_unexpected_cross_folder_grant():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        _seed_minimal_platform(tmp_path)
        apply_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )

        db = _session_factory(tmp_path)()
        try:
            permission = db.query(ProjectFolderPermission).filter(
                ProjectFolderPermission.is_deleted == 0,
                ProjectFolderPermission.subject_type == "user",
                ProjectFolderPermission.actions_json.like("%submit%"),
            ).order_by(ProjectFolderPermission.id.asc()).first()
            assert permission is not None
            permission.actions_json = '["view", "fill", "submit", "approve"]'
            db.commit()
        finally:
            db.close()

        report = build_role_verification(db_path)
        assert report["status"] == "fail"
        assert "action_matrix" in report["failed"]
        matrix = {item["key"]: item for item in report["items"]}["action_matrix"]
        assert matrix["evidence"]["mismatches"]


def test_role_verification_fails_when_memory_is_missing():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        _seed_minimal_platform(tmp_path)
        apply_samples(
            db_path,
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )

        db = _session_factory(tmp_path)()
        try:
            db.execute(text("UPDATE project_memory_entry SET is_deleted = 1 WHERE memory_type = 'field_alias'"))
            db.commit()
        finally:
            db.close()

        report = build_role_verification(db_path)
        assert report["status"] == "fail"
        assert "project_memory" in report["failed"]


if __name__ == "__main__":
    test_role_verification_passes_after_confirmed_sample_apply()
    test_role_verification_fails_on_unexpected_cross_folder_grant()
    test_role_verification_fails_when_memory_is_missing()
