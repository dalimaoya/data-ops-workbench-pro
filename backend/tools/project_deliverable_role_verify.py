"""Read-only verification for real projectized sample role boundaries."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models import ProjectFolder, ProjectMemoryEntry, ProjectSpace, SystemOperationLog, UserAccount
from app.services.project_context import DEFAULT_PROJECT_CODE
from app.services.project_memory import build_project_memory_context, find_project_memory_match, list_project_memory_entries
from app.services.project_permissions import list_permitted_folder_ids, resolve_user_folder_actions
from tools.project_deliverable_apply_samples import FOLDER_SPECS, PERMISSION_SPECS, USER_SPECS, _primary_memory_specs
from tools.project_deliverable_readiness import DEFAULT_DB_PATH


CHECK_ACTIONS = ("view", "fill", "submit", "approve", "writeback", "manage_form", "manage_memory")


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


def _resolve_matrix(
    db: Session,
    *,
    project_id: int,
    folders: dict[str, ProjectFolder],
    users: dict[str, UserAccount],
) -> dict[tuple[str, str], set[str]]:
    resolved: dict[tuple[str, str], set[str]] = {}
    for username, user in users.items():
        for path, folder in folders.items():
            resolved[(username, path)] = resolve_user_folder_actions(
                db,
                user=user,
                project_id=project_id,
                folder_id=folder.id,
            )
    return resolved


def _action_matrix_check(
    db: Session,
    *,
    project_id: int,
    folders: dict[str, ProjectFolder],
    users: dict[str, UserAccount],
) -> VerifyItem:
    expected = _expected_matrix()
    resolved = _resolve_matrix(db, project_id=project_id, folders=folders, users=users)
    mismatches: list[dict[str, Any]] = []
    for key, actions in sorted(resolved.items()):
        expected_actions = expected.get(key, set())
        if actions != expected_actions:
            mismatches.append({
                "username": key[0],
                "folder_path": key[1],
                "expected": sorted(expected_actions),
                "actual": sorted(actions),
            })
    return _item(
        "action_matrix",
        not mismatches,
        "codex sample users have exactly the expected folder action matrix.",
        {
            "mismatches": mismatches,
            "matrix": [
                {
                    "username": key[0],
                    "folder_path": key[1],
                    "actions": sorted(actions),
                }
                for key, actions in sorted(resolved.items())
            ],
        },
    )


def _empty_scope_check(
    db: Session,
    *,
    project_id: int,
    users: dict[str, UserAccount],
) -> VerifyItem:
    user = users.get("codex_no_scope")
    evidence: dict[str, Any] = {"username": "codex_no_scope", "actions": {}}
    if user is None:
        return _item("empty_scope", False, "codex_no_scope is missing or disabled.", evidence)
    failures: list[dict[str, Any]] = []
    for action in CHECK_ACTIONS:
        folder_ids = list_permitted_folder_ids(db, user=user, project_id=project_id, action=action)
        evidence["actions"][action] = folder_ids
        if folder_ids:
            failures.append({"action": action, "folder_ids": folder_ids})
    return _item(
        "empty_scope",
        not failures,
        "codex_no_scope has no project folder permissions for checked actions.",
        {**evidence, "failures": failures},
    )


def _memory_check(db: Session, *, project_id: int, root_folder_id: int | None, admin: UserAccount | None) -> VerifyItem:
    expected_memory = {
        spec.memory_type: spec.key
        for spec in _primary_memory_specs(db)
    }
    memory_rows = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == project_id,
        ProjectMemoryEntry.is_deleted == 0,
        ProjectMemoryEntry.status == "confirmed",
        ProjectMemoryEntry.source_type == "manual",
        ProjectMemoryEntry.memory_type.in_(list(expected_memory)),
    ).all()
    signatures = {f"{row.memory_type}:{row.memory_key}" for row in memory_rows}
    expected_signatures = {f"{memory_type}:{key}" for memory_type, key in expected_memory.items()}
    context = build_project_memory_context(
        db,
        project_id=project_id,
        folder_id=root_folder_id,
        memory_types=list(expected_memory),
        user=admin,
    )
    listed = list_project_memory_entries(
        db,
        project_id=project_id,
        folder_id=root_folder_id,
        status="confirmed",
        page=1,
        page_size=20,
        user=admin,
    )
    matches: dict[str, Any] = {}
    for memory_type, key in expected_memory.items():
        matches[memory_type] = find_project_memory_match(
            db,
            project_id=project_id,
            folder_id=root_folder_id,
            memory_type=memory_type,
            key=key,
            include_value=True,
        )
    passed = (
        expected_signatures.issubset(signatures)
        and len(context.get("items") or []) >= len(expected_signatures)
        and all(matches.values())
        and listed.get("total", 0) >= len(expected_signatures)
    )
    return _item(
        "project_memory",
        passed,
        "manual project memory is visible in folder context and usable by memory matching.",
        {
            "expected_signatures": sorted(expected_signatures),
            "actual_signatures": sorted(signatures),
            "context_item_count": len(context.get("items") or []),
            "list_total": listed.get("total"),
            "matches": matches,
        },
    )


def _audit_check(db: Session, *, project_id: int) -> VerifyItem:
    count = db.query(SystemOperationLog).filter(
        SystemOperationLog.project_id == project_id,
        SystemOperationLog.operation_module == "项目化验收样本",
        SystemOperationLog.operation_status == "success",
    ).count()
    return _item(
        "sample_audit",
        count >= 1,
        "projectized sample writes are traceable in system operation logs.",
        {"operation_module": "项目化验收样本", "success_count": count},
    )


def build_role_verification(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    db, engine = _readonly_session(db_path)
    try:
        project = _get_default_project(db)
        if project is None:
            items = [_item("project", False, "Default enabled project is missing.", {})]
            return _report(db_path, items)

        folders = _folders_by_path(db, project.id)
        users = _users_by_username(db)
        admin = db.query(UserAccount).filter(
            UserAccount.role.in_(["superadmin", "admin"]),
            UserAccount.status == "enabled",
        ).order_by(UserAccount.id.asc()).first()
        root_folder = db.query(ProjectFolder).filter(
            ProjectFolder.project_id == project.id,
            ProjectFolder.path == "/",
            ProjectFolder.is_deleted == 0,
        ).first()
        expected_folder_paths = {spec["path"] for spec in FOLDER_SPECS}
        expected_usernames = {spec["username"] for spec in USER_SPECS}
        items = [
            _item(
                "folders",
                set(folders) == expected_folder_paths,
                "expected business folders exist under the default project.",
                {
                    "expected": sorted(expected_folder_paths),
                    "actual": sorted(folders),
                },
            ),
            _item(
                "users",
                set(users) == expected_usernames and all(user.role == "operator" for user in users.values()),
                "expected codex sample users are enabled operator accounts.",
                {
                    "expected": sorted(expected_usernames),
                    "actual": sorted(users),
                    "roles": {username: user.role for username, user in users.items()},
                },
            ),
        ]
        if set(folders) == expected_folder_paths and set(users) == expected_usernames:
            items.append(_action_matrix_check(db, project_id=project.id, folders=folders, users=users))
            items.append(_empty_scope_check(db, project_id=project.id, users=users))
        else:
            items.append(_item("action_matrix", False, "Cannot verify matrix until folders and users exist.", {}))
            items.append(_item("empty_scope", False, "Cannot verify empty scope until codex_no_scope exists.", {}))
        items.append(_memory_check(db, project_id=project.id, root_folder_id=root_folder.id if root_folder else None, admin=admin))
        items.append(_audit_check(db, project_id=project.id))
        return _report(db_path, items)
    finally:
        db.close()
        engine.dispose()


def _report(db_path: Path, items: list[VerifyItem]) -> dict[str, Any]:
    failed = [item.key for item in items if item.status != "pass"]
    return {
        "status": "pass" if not failed else "fail",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_path": str(db_path.expanduser().resolve()),
        "writes_database": False,
        "failed": failed,
        "items": [_item_to_dict(item) for item in items],
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Projectized Sample Role Verification",
        "",
        f"- Status: **{report['status']}**",
        f"- Database: `{report['db_path']}`",
        f"- Generated at: `{report['generated_at']}`",
        f"- Writes database: `{report['writes_database']}`",
        "",
        "## Items",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for item in report.get("items") or []:
        lines.append(f"| {item['key']} | {item['status']} | {item['detail']} |")
    if report.get("failed"):
        lines.extend(["", "## Failed", ""])
        for key in report["failed"]:
            lines.append(f"- {key}")
    lines.extend([
        "",
        "## Safety Notes",
        "",
        "- This verifier opens the SQLite database in read-only mode.",
        "- It does not read password hashes, datasource passwords, AI keys, webhook secrets, or business table rows.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify real codex sample role boundaries without writing the DB.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args()

    report = build_role_verification(args.db)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
