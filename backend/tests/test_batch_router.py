"""P5-3 (HTTP smoke): the /api/form-fill /batches endpoints — create -> validate ->
submit -> review happy path + the execute-writeback confirm gate. Writeback itself
(real DB) is covered by tests_realdb; this verifies request parsing, serialization,
status codes, and route wiring."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import ProjectForm, UserAccount
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.utils.auth import get_current_user

SCHEMA = {"fields": [
    {"field_name": "id", "field_alias": "ID", "required": True, "editable": True},
    {"field_name": "name", "field_alias": "名称", "required": True, "editable": True},
]}


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    form = ProjectForm(project_id=project.id, folder_id=root.id, table_config_id=1, form_code="F1",
                       form_name="批量表单", form_schema_json=json.dumps(SCHEMA), multi_row_enabled=1,
                       design_mode="schema", current_version_id=None, submit_mode="review_writeback",
                       status="enabled", created_by="admin", updated_by="admin")
    db.add(form)
    db.commit()

    def _override_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    yield TestClient(app), form, root
    app.dependency_overrides.clear()
    db.close()


def test_batch_create_validate_submit_review_flow(client):
    c, form, root = client
    base = "/api/form-fill"

    r = c.post(f"{base}/forms/{form.id}/batches", json={
        "folder_id": root.id,
        "rows": [{"data": {"id": "1", "name": "a"}}, {"data": {"id": "2", "name": "b"}}],
    })
    assert r.status_code == 200, r.text
    batch = r.json()
    assert batch["status"] == "draft" and batch["row_total"] == 2 and len(batch["rows"]) == 2
    bid = batch["id"]

    r = c.post(f"{base}/batches/{bid}/validate")
    assert r.status_code == 200 and r.json()["valid"] is True

    r = c.post(f"{base}/batches/{bid}/submit")
    assert r.status_code == 200 and r.json()["status"] == "submitted"

    r = c.post(f"{base}/batches/{bid}/review", json={"action": "approve", "comment": "ok"})
    assert r.status_code == 200 and r.json()["status"] == "approved"

    # execute-writeback requires confirm
    r = c.post(f"{base}/batches/{bid}/execute-writeback", json={"confirm": False})
    assert r.status_code == 400

    # GET + list
    assert c.get(f"{base}/batches/{bid}").json()["batch_code"] == batch["batch_code"]
    assert any(b["id"] == bid for b in c.get(f"{base}/forms/{form.id}/batches").json()["items"])


def test_batch_create_on_non_multirow_form_400(client):
    c, form, root = client
    # flip the form to single-row -> the batch API must reject it
    from app.database import get_db as _gd
    db = next(app.dependency_overrides[_gd]())
    f = db.query(ProjectForm).get(form.id)
    f.multi_row_enabled = 0
    db.commit()
    r = c.post(f"/api/form-fill/forms/{form.id}/batches", json={"folder_id": root.id, "rows": []})
    assert r.status_code == 400
