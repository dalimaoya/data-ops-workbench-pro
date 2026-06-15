"""v6 folder_type backfill: form-bearing default folders -> business, idempotent, no override."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import ProjectFolder, ProjectForm
from app.services.folder_type_backfill import backfill_folder_types
from app.services.project_context import ensure_default_project, ensure_project_root_folder


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _folder(db, project_id, name, path, folder_type="data"):
    f = ProjectFolder(project_id=project_id, folder_name=name, path=path, folder_type=folder_type)
    db.add(f)
    db.flush()
    return f


def _form_in(db, project_id, folder_id, code):
    db.add(ProjectForm(
        project_id=project_id,
        folder_id=folder_id,
        table_config_id=1,
        form_code=code,
        form_name=code,
        form_schema_json="{}",
    ))


def test_backfill_marks_form_folders_business_without_overriding_explicit_types():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            ensure_project_root_folder(db, project.id)

            f_form = _folder(db, project.id, "住建局", "/住建局")              # data + has form -> business
            f_empty = _folder(db, project.id, "空目录", "/空目录")             # data + no form -> stays data
            f_explicit = _folder(db, project.id, "城管局", "/城管局", "department")  # explicit + has form -> untouched
            _form_in(db, project.id, f_form.id, "F_FORM")
            _form_in(db, project.id, f_explicit.id, "F_EXPLICIT")
            db.commit()

            report = backfill_folder_types(db)
            assert report["updated"] == 1
            assert db.get(ProjectFolder,f_form.id).folder_type == "business"
            assert db.get(ProjectFolder,f_empty.id).folder_type == "data"
            assert db.get(ProjectFolder,f_explicit.id).folder_type == "department"

            # Idempotent: a second run changes nothing.
            again = backfill_folder_types(db)
            assert again["updated"] == 0
        finally:
            db.close()


def test_backfill_dry_run_does_not_write():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            ensure_project_root_folder(db, project.id)
            f = _folder(db, project.id, "住建局", "/住建局")
            _form_in(db, project.id, f.id, "F1")
            db.commit()

            report = backfill_folder_types(db, dry_run=True)
            assert report["updated"] == 1
            assert db.get(ProjectFolder,f.id).folder_type == "data"  # not written
        finally:
            db.close()


if __name__ == "__main__":
    test_backfill_marks_form_folders_business_without_overriding_explicit_types()
    test_backfill_dry_run_does_not_write()
