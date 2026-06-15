"""UI-facing payload verification tool coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import ProjectFolder
from tools import project_deliverable_ui_payload_verify as ui_verify
from tools.project_deliverable_apply_samples import FOLDER_SPECS, PERMISSION_SPECS, apply_samples
from tests.test_project_deliverable_apply_samples import _seed_minimal_platform


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _folder_maps(tmp_path: Path) -> tuple[dict[int, str], dict[str, int]]:
    db = _session_factory(tmp_path)()
    try:
        folders = db.query(ProjectFolder).filter(ProjectFolder.is_deleted == 0).all()
        id_to_path = {folder.id: folder.path for folder in folders}
        path_to_id = {folder.path: folder.id for folder in folders}
        return id_to_path, path_to_id
    finally:
        db.close()


def _expected_matrix() -> dict[tuple[str, str], set[str]]:
    folder_by_key = {spec["key"]: spec["path"] for spec in FOLDER_SPECS}
    return {
        (spec["username"], folder_by_key[spec["folder_key"]]): set(spec["actions"])
        for spec in PERMISSION_SPECS
    }


def _run_with_fake_api(tmp_path: Path, fake_api):
    old_api = ui_verify._api_get
    old_token = ui_verify._token_for
    try:
        ui_verify._api_get = fake_api
        ui_verify._token_for = lambda user: user.username
        return ui_verify.build_ui_payload_verification(tmp_path / "platform.db", base_url="http://local.test")
    finally:
        ui_verify._api_get = old_api
        ui_verify._token_for = old_token


def _normal_fake_api(tmp_path: Path):
    id_to_path, path_to_id = _folder_maps(tmp_path)
    expected = _expected_matrix()

    def fake_api(_base_url: str, path: str, token: str, params: dict | None = None):
        params = params or {}
        parsed = urlparse(path)
        if parsed.path.endswith("/folder-permissions/effective"):
            folder_path = id_to_path.get(int(params.get("folder_id")))
            actions = expected.get((token, folder_path), set())
            action = params.get("action", "view")
            permitted_folder_ids = [
                path_to_id[path]
                for (username, path), action_set in expected.items()
                if username == token and action in action_set
            ]
            return {
                "status_code": 200,
                "json": {
                    "actions": sorted(actions),
                    "action": action,
                    "allowed": action in actions,
                    "permitted_folder_ids": sorted(permitted_folder_ids),
                },
            }
        if parsed.path.endswith("/folders"):
            return {"status_code": 200, "json": {"items": [{"id": value} for value in path_to_id.values()]}}
        return {"status_code": 200, "json": {"items": [], "total": 0}}

    return fake_api


def test_ui_payload_verification_passes_with_expected_frontend_payloads():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        apply_samples(
            tmp_path / "platform.db",
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )

        report = _run_with_fake_api(tmp_path, _normal_fake_api(tmp_path))

        assert report["status"] == "pass"
        assert report["writes_database"] is False
        assert report["writes_browser_storage"] is False
        assert report["failed"] == []


def test_ui_payload_verification_fails_when_effective_action_is_too_broad():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        apply_samples(
            tmp_path / "platform.db",
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )
        base_api = _normal_fake_api(tmp_path)

        def fake_api(base_url: str, path: str, token: str, params: dict | None = None):
            response = base_api(base_url, path, token, params)
            if path.endswith("/folder-permissions/effective") and token == "codex_no_scope":
                response = {
                    **response,
                    "json": {
                        **response["json"],
                        "actions": ["view"],
                        "allowed": True,
                    },
                }
            return response

        report = _run_with_fake_api(tmp_path, fake_api)

        assert report["status"] == "fail"
        assert "ui_effective_permissions" in report["failed"]
        assert "ui_empty_scope" in report["failed"]


def test_ui_payload_verification_fails_when_empty_scope_receives_rows():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _seed_minimal_platform(tmp_path)
        apply_samples(
            tmp_path / "platform.db",
            confirm_user_approved=True,
            backup_dir=tmp_path / "backups",
            credentials_path=tmp_path / "credentials.json",
        )
        base_api = _normal_fake_api(tmp_path)

        def fake_api(base_url: str, path: str, token: str, params: dict | None = None):
            if token == "codex_no_scope" and path == "/api/form-fill/tasks":
                return {"status_code": 200, "json": {"items": [{"id": 1}], "total": 1}}
            return base_api(base_url, path, token, params)

        report = _run_with_fake_api(tmp_path, fake_api)

        assert report["status"] == "fail"
        assert "ui_empty_scope" in report["failed"]


if __name__ == "__main__":
    test_ui_payload_verification_passes_with_expected_frontend_payloads()
    test_ui_payload_verification_fails_when_effective_action_is_too_broad()
    test_ui_payload_verification_fails_when_empty_scope_receives_rows()
