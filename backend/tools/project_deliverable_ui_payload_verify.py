"""Read-only UI payload verification for real projectized sample accounts."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models import ProjectFolder, ProjectSpace, UserAccount
from app.services.project_context import DEFAULT_PROJECT_CODE
from app.utils.auth import create_access_token
from tools.project_deliverable_apply_samples import FOLDER_SPECS, PERMISSION_SPECS, USER_SPECS
from tools.project_deliverable_readiness import DEFAULT_DB_PATH
from tools.project_deliverable_role_verify import CHECK_ACTIONS


DEFAULT_BASE_URL = "http://127.0.0.1:9590"


@dataclass(frozen=True)
class VerifyItem:
    key: str
    status: str
    detail: str
    evidence: dict[str, Any]


def _readonly_session(db_path: Path) -> tuple[Session, Any]:
    resolved = db_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"platform database not found: {resolved}")
    uri_path = quote(str(resolved), safe="/:")
    engine = create_engine(
        f"sqlite:///file:{uri_path}?mode=ro&uri=true",
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal(), engine


def _item(key: str, passed: bool, detail: str, evidence: dict[str, Any]) -> VerifyItem:
    return VerifyItem(key=key, status="pass" if passed else "fail", detail=detail, evidence=evidence)


def _item_to_dict(item: VerifyItem) -> dict[str, Any]:
    return {
        "key": item.key,
        "status": item.status,
        "detail": item.detail,
        "evidence": item.evidence,
    }


def _get_default_project(db: Session) -> ProjectSpace | None:
    return db.query(ProjectSpace).filter(
        ProjectSpace.project_code == DEFAULT_PROJECT_CODE,
        ProjectSpace.is_deleted == 0,
        ProjectSpace.status == "enabled",
    ).first()


def _folders_by_path(db: Session, project_id: int) -> dict[str, ProjectFolder]:
    paths = [spec["path"] for spec in FOLDER_SPECS]
    rows = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project_id,
        ProjectFolder.path.in_(paths),
        ProjectFolder.is_deleted == 0,
    ).all()
    return {row.path: row for row in rows}


def _users_by_username(db: Session) -> dict[str, UserAccount]:
    usernames = [spec["username"] for spec in USER_SPECS]
    rows = db.query(UserAccount).filter(
        UserAccount.username.in_(usernames),
        UserAccount.status == "enabled",
    ).all()
    return {row.username: row for row in rows}


def _expected_matrix() -> dict[tuple[str, str], set[str]]:
    matrix: dict[tuple[str, str], set[str]] = {}
    folder_by_key = {spec["key"]: spec["path"] for spec in FOLDER_SPECS}
    for spec in PERMISSION_SPECS:
        matrix[(spec["username"], folder_by_key[spec["folder_key"]])] = set(spec["actions"])
    return matrix


def _token_for(user: UserAccount) -> str:
    return create_access_token({"sub": user.username, "role": user.role})


def _api_get(base_url: str, path: str, token: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    query = f"?{urlencode({k: v for k, v in (params or {}).items() if v is not None})}" if params else ""
    url = urljoin(base_url.rstrip("/") + "/", path.lstrip("/")) + query
    req = Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Accept-Language": "zh",
        },
    )
    try:
        with urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8")
            return {
                "status_code": resp.status,
                "json": json.loads(body) if body else {},
            }
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return {
            "status_code": exc.code,
            "error": detail[:500],
        }
    except URLError as exc:
        return {
            "status_code": 0,
            "error": str(exc.reason),
        }


def _count_payload(payload: dict[str, Any]) -> int | None:
    data = payload.get("json")
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("total"), int):
        return data["total"]
    for key in ("items", "data"):
        if isinstance(data.get(key), list):
            return len(data[key])
    return None


def _effective_payload_check(
    *,
    base_url: str,
    project_id: int,
    folders: dict[str, ProjectFolder],
    users: dict[str, UserAccount],
) -> VerifyItem:
    expected = _expected_matrix()
    mismatches: list[dict[str, Any]] = []
    matrix: list[dict[str, Any]] = []
    checked_action_failures: list[dict[str, Any]] = []

    for username, user in sorted(users.items()):
        token = _token_for(user)
        for folder_path, folder in sorted(folders.items()):
            expected_actions = expected.get((username, folder_path), set())
            response = _api_get(
                base_url,
                f"/api/projects/{project_id}/folder-permissions/effective",
                token,
                {"folder_id": folder.id, "action": "view"},
            )
            payload = response.get("json") if response.get("status_code") == 200 else {}
            actual_actions = set(payload.get("actions") or []) if isinstance(payload, dict) else set()
            matrix.append({
                "username": username,
                "folder_path": folder_path,
                "status_code": response.get("status_code"),
                "actions": sorted(actual_actions),
            })
            if response.get("status_code") != 200 or actual_actions != expected_actions:
                mismatches.append({
                    "username": username,
                    "folder_path": folder_path,
                    "expected": sorted(expected_actions),
                    "actual": sorted(actual_actions),
                    "status_code": response.get("status_code"),
                    "error": response.get("error"),
                })

            for action in CHECK_ACTIONS:
                action_response = _api_get(
                    base_url,
                    f"/api/projects/{project_id}/folder-permissions/effective",
                    token,
                    {"folder_id": folder.id, "action": action},
                )
                action_payload = action_response.get("json") if action_response.get("status_code") == 200 else {}
                actual_allowed = bool(action_payload.get("allowed")) if isinstance(action_payload, dict) else False
                expected_allowed = action in expected_actions
                if action_response.get("status_code") != 200 or actual_allowed != expected_allowed:
                    checked_action_failures.append({
                        "username": username,
                        "folder_path": folder_path,
                        "action": action,
                        "expected_allowed": expected_allowed,
                        "actual_allowed": actual_allowed,
                        "status_code": action_response.get("status_code"),
                        "error": action_response.get("error"),
                    })

    return _item(
        "ui_effective_permissions",
        not mismatches and not checked_action_failures,
        "front-end effective permission payload matches the real sample folder action matrix.",
        {
            "mismatches": mismatches,
            "checked_action_failures": checked_action_failures,
            "matrix": matrix,
        },
    )


def _empty_scope_payload_check(
    *,
    base_url: str,
    project_id: int,
    folders: dict[str, ProjectFolder],
    users: dict[str, UserAccount],
) -> VerifyItem:
    user = users.get("codex_no_scope")
    evidence: dict[str, Any] = {"username": "codex_no_scope", "folder_checks": [], "module_checks": []}
    if user is None:
        return _item("ui_empty_scope", False, "codex_no_scope is missing or disabled.", evidence)

    token = _token_for(user)
    failures: list[dict[str, Any]] = []
    for folder_path, folder in sorted(folders.items()):
        response = _api_get(
            base_url,
            f"/api/projects/{project_id}/folder-permissions/effective",
            token,
            {"folder_id": folder.id, "action": "view"},
        )
        payload = response.get("json") if response.get("status_code") == 200 else {}
        folder_result = {
            "folder_path": folder_path,
            "status_code": response.get("status_code"),
            "actions": payload.get("actions") if isinstance(payload, dict) else None,
            "allowed": payload.get("allowed") if isinstance(payload, dict) else None,
        }
        evidence["folder_checks"].append(folder_result)
        if response.get("status_code") != 200 or folder_result["actions"] or folder_result["allowed"]:
            failures.append({**folder_result, "kind": "folder_permission"})

    first_folder = next(iter(sorted(folders.values(), key=lambda item: item.path)), None)
    module_paths = [
        ("/api/form-fill/forms", {"project_id": project_id, "folder_id": first_folder.id if first_folder else None}),
        ("/api/form-fill/tasks", {"project_id": project_id, "folder_id": first_folder.id if first_folder else None}),
        ("/api/form-fill/submissions", {"project_id": project_id, "folder_id": first_folder.id if first_folder else None}),
        ("/api/data-maintenance/tables", {"project_id": project_id, "page": 1, "page_size": 5}),
        ("/api/logs/system", {"project_id": project_id, "page": 1, "page_size": 5}),
        ("/api/logs/writeback", {"project_id": project_id, "page": 1, "page_size": 5}),
        ("/api/project-memory", {"project_id": project_id, "folder_id": first_folder.id if first_folder else None, "status": "confirmed"}),
    ]
    for path, params in module_paths:
        response = _api_get(base_url, path, token, params)
        total = _count_payload(response)
        module_result = {
            "path": path,
            "status_code": response.get("status_code"),
            "total": total,
        }
        evidence["module_checks"].append(module_result)
        if response.get("status_code") != 200 or (total is not None and total != 0):
            failures.append({**module_result, "kind": "module_payload"})

    return _item(
        "ui_empty_scope",
        not failures,
        "empty-scope sample account receives no effective actions and no protected module rows.",
        {**evidence, "failures": failures},
    )


def _module_payload_smoke_check(
    *,
    base_url: str,
    project_id: int,
    folders: dict[str, ProjectFolder],
    users: dict[str, UserAccount],
) -> VerifyItem:
    failures: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    folder = folders.get("/住建局") or next(iter(folders.values()), None)
    module_paths = [
        ("/api/projects/default", {}),
        (f"/api/projects/{project_id}/folders", {}),
        ("/api/form-fill/forms", {"project_id": project_id, "folder_id": folder.id if folder else None}),
        ("/api/form-fill/tasks", {"project_id": project_id, "folder_id": folder.id if folder else None}),
        ("/api/form-fill/submissions", {"project_id": project_id, "folder_id": folder.id if folder else None}),
        ("/api/data-maintenance/tables", {"project_id": project_id, "page": 1, "page_size": 5}),
        ("/api/logs/system", {"project_id": project_id, "page": 1, "page_size": 5}),
        ("/api/logs/writeback", {"project_id": project_id, "page": 1, "page_size": 5}),
    ]
    for username, user in sorted(users.items()):
        token = _token_for(user)
        for path, params in module_paths:
            response = _api_get(base_url, path, token, params)
            result = {
                "username": username,
                "path": path,
                "status_code": response.get("status_code"),
                "total": _count_payload(response),
            }
            checks.append(result)
            if response.get("status_code") != 200:
                failures.append({**result, "error": response.get("error")})

    return _item(
        "ui_module_payload_smoke",
        not failures,
        "critical front-end module payloads return successfully for all sample accounts.",
        {
            "failures": failures,
            "checks": checks,
        },
    )


def build_ui_payload_verification(
    db_path: Path = DEFAULT_DB_PATH,
    *,
    base_url: str = DEFAULT_BASE_URL,
) -> dict[str, Any]:
    db, engine = _readonly_session(db_path)
    try:
        project = _get_default_project(db)
        if project is None:
            items = [_item("preflight", False, "default project is missing.", {})]
        else:
            folders = _folders_by_path(db, project.id)
            users = _users_by_username(db)
            expected_folders = {spec["path"] for spec in FOLDER_SPECS}
            expected_users = {spec["username"] for spec in USER_SPECS}
            preflight_failures = {
                "missing_folders": sorted(expected_folders - set(folders)),
                "missing_users": sorted(expected_users - set(users)),
            }
            preflight = _item(
                "preflight",
                not preflight_failures["missing_folders"] and not preflight_failures["missing_users"],
                "real sample folders and users exist before UI payload verification.",
                preflight_failures,
            )
            items = [preflight]
            if preflight.status == "pass":
                items.extend([
                    _effective_payload_check(
                        base_url=base_url,
                        project_id=project.id,
                        folders=folders,
                        users=users,
                    ),
                    _empty_scope_payload_check(
                        base_url=base_url,
                        project_id=project.id,
                        folders=folders,
                        users=users,
                    ),
                    _module_payload_smoke_check(
                        base_url=base_url,
                        project_id=project.id,
                        folders=folders,
                        users=users,
                    ),
                ])
        failed = [item.key for item in items if item.status != "pass"]
        return {
            "status": "pass" if not failed else "fail",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "db_path": str(db_path.expanduser().resolve()),
            "base_url": base_url,
            "writes_database": False,
            "writes_browser_storage": False,
            "failed": failed,
            "items": [_item_to_dict(item) for item in items],
        }
    finally:
        db.close()
        engine.dispose()


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Projectized UI Payload Verification",
        "",
        f"- Status: **{report['status']}**",
        f"- Generated at: `{report['generated_at']}`",
        f"- Database: `{report['db_path']}`",
        f"- Base URL: `{report['base_url']}`",
        f"- Writes database: `{report['writes_database']}`",
        f"- Writes browser storage: `{report['writes_browser_storage']}`",
        "",
        "## Results",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for item in report.get("items") or []:
        lines.append(f"| {item['key']} | {item['status']} | {item['detail']} |")
    lines.extend(["", "## Failed Checks", ""])
    failed = report.get("failed") or []
    if failed:
        for key in failed:
            lines.append(f"- {key}")
    else:
        lines.append("- None")
    lines.extend([
        "",
        "## Safety Notes",
        "",
        "- This verifier calls local GET APIs with short-lived in-memory JWTs.",
        "- It does not print tokens, passwords, password hashes, data-source secrets, or AI keys.",
        "- It does not create submissions, approve records, write back data, download backups, restore backups, or run DDL.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify real sample account UI-facing permission payloads.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Local app base URL")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args()

    report = build_ui_payload_verification(args.db, base_url=args.base_url)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
