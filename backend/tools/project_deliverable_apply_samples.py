"""Apply or roll back confirmed projectized delivery sample data.

This tool is intentionally separate from the read-only gate. It writes the
local platform SQLite database only after an explicit confirmation flag, takes
a database backup before changes, and keeps generated sample credentials out of
Markdown documentation.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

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
    _now_bjt,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.auth import hash_password
from tools.project_deliverable_readiness import DEFAULT_DB_PATH, analyze_database


OPERATOR = "codex_delivery_sample"
SAMPLE_MARK = "项目化真实验收样本"

FOLDER_SPECS = (
    {"key": "housing", "name": "住建局", "path": "/住建局", "sort_no": 10},
    {"key": "city_admin", "name": "城管局", "path": "/城管局", "sort_no": 20},
)

USER_SPECS = (
    {"key": "form_manager", "username": "codex_form_manager", "display_name": "Codex 表单管理员"},
    {"key": "filler_housing", "username": "codex_filler_zhujian", "display_name": "Codex 住建局填报员"},
    {"key": "filler_city_admin", "username": "codex_filler_chengguan", "display_name": "Codex 城管局填报员"},
    {"key": "reviewer_housing", "username": "codex_reviewer_zhujian", "display_name": "Codex 住建局审核员"},
    {"key": "writeback_housing", "username": "codex_writeback_zhujian", "display_name": "Codex 住建局回写员"},
    {"key": "no_scope", "username": "codex_no_scope", "display_name": "Codex 空授权账号"},
)

PERMISSION_SPECS = (
    {
        "key": "manager_housing",
        "username": "codex_form_manager",
        "folder_key": "housing",
        "actions": ("view", "manage_form"),
    },
    {
        "key": "manager_city_admin",
        "username": "codex_form_manager",
        "folder_key": "city_admin",
        "actions": ("view", "manage_form"),
    },
    {
        "key": "filler_housing",
        "username": "codex_filler_zhujian",
        "folder_key": "housing",
        "actions": ("view", "fill", "submit"),
    },
    {
        "key": "filler_city_admin",
        "username": "codex_filler_chengguan",
        "folder_key": "city_admin",
        "actions": ("view", "fill", "submit"),
    },
    {
        "key": "reviewer_housing",
        "username": "codex_reviewer_zhujian",
        "folder_key": "housing",
        "actions": ("view", "approve"),
    },
    {
        "key": "writeback_housing",
        "username": "codex_writeback_zhujian",
        "folder_key": "housing",
        "actions": ("writeback",),
    },
)


@dataclass(frozen=True)
class MemorySpec:
    memory_type: str
    key: str
    value: str
    aliases: list[str]


def _connect_session(db_path: Path) -> tuple[Session, Any]:
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal(), engine


def _create_sqlite_backup(db_path: Path, backup_dir: Path, *, prefix: str) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    backup_path = backup_dir / f"{prefix}-{timestamp}.db"
    source = sqlite3.connect(str(db_path))
    try:
        target = sqlite3.connect(str(backup_path))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    return backup_path


def _generate_password() -> str:
    # Keep the format compatible with the existing user-management strength rule.
    return f"Codex{secrets.token_urlsafe(14)}A1"


def _write_credentials(credentials_path: Path, credentials: list[dict[str, str]]) -> None:
    if not credentials:
        return
    credentials_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "purpose": "local projectized delivery sample accounts",
        "warning": "Do not commit this file. The data directory is ignored by git.",
        "accounts": credentials,
    }
    credentials_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    credentials_path.chmod(0o600)


def _safe_json_params(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _get_default_project(db: Session) -> ProjectSpace:
    project = ensure_default_project(db)
    project.status = "enabled"
    project.is_deleted = 0
    project.updated_by = OPERATOR
    project.updated_at = _now_bjt()
    db.flush()
    return project


def _ensure_folder(db: Session, *, project: ProjectSpace, root: ProjectFolder, spec: dict[str, Any]) -> tuple[ProjectFolder, str]:
    existing = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project.id,
        ProjectFolder.path == spec["path"],
    ).first()
    if existing:
        action = "reused"
        if existing.is_deleted:
            action = "restored"
        existing.is_deleted = 0
        existing.parent_id = root.id
        existing.folder_name = spec["name"]
        existing.folder_type = "fill"
        existing.sort_no = spec["sort_no"]
        existing.remark = f"{SAMPLE_MARK}目录"
        existing.updated_by = OPERATOR
        existing.updated_at = _now_bjt()
        db.flush()
        return existing, action

    folder = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name=spec["name"],
        folder_type="fill",
        path=spec["path"],
        sort_no=spec["sort_no"],
        remark=f"{SAMPLE_MARK}目录",
        created_by=OPERATOR,
        updated_by=OPERATOR,
    )
    db.add(folder)
    db.flush()
    return folder, "created"


def _ensure_user(db: Session, spec: dict[str, str]) -> tuple[UserAccount, str, str | None]:
    user = db.query(UserAccount).filter(UserAccount.username == spec["username"]).first()
    generated_password: str | None = None
    if user is None:
        generated_password = _generate_password()
        user = UserAccount(
            username=spec["username"],
            display_name=spec["display_name"],
            password_hash=hash_password(generated_password),
            role="operator",
            status="enabled",
        )
        db.add(user)
        db.flush()
        return user, "created", generated_password

    action = "reused"
    if user.status != "enabled":
        generated_password = _generate_password()
        user.password_hash = hash_password(generated_password)
        action = "enabled_reset_password"
    user.status = "enabled"
    user.role = "operator"
    user.display_name = spec["display_name"]
    user.updated_at = _now_bjt()
    db.flush()
    return user, action, generated_password


def _primary_memory_specs(db: Session) -> list[MemorySpec]:
    table = db.query(TableConfig).filter(
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    ).order_by(TableConfig.id.asc()).first()
    if table is None:
        return [
            MemorySpec("table_alias", "target_table", "目标业务表", ["目标业务表"]),
            MemorySpec("field_alias", "dept_code", "部门编码", ["部门编码"]),
            MemorySpec("import_mapping", "部门编码", json.dumps({"target_field": "dept_code"}, ensure_ascii=False), ["部门编码"]),
        ]

    field = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table.id,
        FieldConfig.is_deleted == 0,
        FieldConfig.field_name != "id",
    ).order_by(FieldConfig.field_order_no.asc(), FieldConfig.id.asc()).first()
    field_name = field.field_name if field else "dept_code"
    field_alias = field.field_alias if field and field.field_alias else "部门编码"
    table_alias = table.table_alias or table.table_name
    return [
        MemorySpec("table_alias", table.table_name, table_alias, [table_alias]),
        MemorySpec("field_alias", field_name, field_alias, [field_alias]),
        MemorySpec(
            "import_mapping",
            field_alias,
            json.dumps({"target_field": field_name}, ensure_ascii=False),
            [field_alias],
        ),
    ]


def _ensure_memory(db: Session, *, project_id: int, spec: MemorySpec) -> tuple[ProjectMemoryEntry, str]:
    existing = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == project_id,
        ProjectMemoryEntry.folder_id.is_(None),
        ProjectMemoryEntry.memory_type == spec.memory_type,
        ProjectMemoryEntry.memory_key == spec.key,
        ProjectMemoryEntry.is_deleted == 0,
    ).first()
    if existing:
        if existing.source_type == "manual" and existing.status == "confirmed":
            return existing, "reused"
        existing.memory_value = spec.value
        existing.aliases_json = json.dumps(spec.aliases, ensure_ascii=False)
        existing.source_type = "manual"
        existing.confidence = 1.0
        existing.status = "confirmed"
        existing.remark = f"{SAMPLE_MARK}项目记忆"
        existing.updated_by = OPERATOR
        existing.updated_at = _now_bjt()
        db.flush()
        return existing, "updated_to_manual"

    row = ProjectMemoryEntry(
        project_id=project_id,
        folder_id=None,
        memory_type=spec.memory_type,
        memory_key=spec.key,
        memory_value=spec.value,
        aliases_json=json.dumps(spec.aliases, ensure_ascii=False),
        source_type="manual",
        confidence=1.0,
        status="confirmed",
        remark=f"{SAMPLE_MARK}项目记忆",
        created_by=OPERATOR,
        updated_by=OPERATOR,
    )
    db.add(row)
    db.flush()
    return row, "created"


def _log_sample_operation(
    db: Session,
    *,
    project_id: int,
    op_type: str,
    target_id: int | None = None,
    target_name: str | None = None,
    message: str,
    params: dict[str, Any] | None = None,
) -> None:
    db.add(
        SystemOperationLog(
            project_id=project_id,
            operation_type=op_type,
            operation_module="项目化验收样本",
            target_id=target_id,
            target_name=target_name,
            operation_status="success",
            operation_message=message,
            request_method="TOOL",
            request_path="backend/tools/project_deliverable_apply_samples.py",
            request_params_json=_safe_json_params(params or {}),
            operator_user=OPERATOR,
        )
    )


def _counts_by_action(items: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        action = str(item.get("action") or "unknown")
        counts[action] = counts.get(action, 0) + 1
    return counts


def apply_samples(
    db_path: Path = DEFAULT_DB_PATH,
    *,
    confirm_user_approved: bool = False,
    backup_dir: Path | None = None,
    credentials_path: Path | None = None,
) -> dict[str, Any]:
    if not confirm_user_approved:
        raise RuntimeError("Refusing to write samples without --confirm-user-approved.")
    db_path = db_path.expanduser().resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"platform database not found: {db_path}")

    backup_path = _create_sqlite_backup(
        db_path,
        backup_dir or db_path.parent / "project-deliverable-sample-backups",
        prefix="platform-before-apply-samples",
    )
    credentials_path = credentials_path or db_path.parent / "project-deliverable-sample-credentials.json"
    db, engine = _connect_session(db_path)
    credentials: list[dict[str, str]] = []
    result: dict[str, Any] = {
        "mode": "apply",
        "writes_database": True,
        "db_path": str(db_path),
        "backup_path": str(backup_path),
        "credentials_path": str(credentials_path),
        "folders": [],
        "users": [],
        "permissions": [],
        "project_memory": [],
    }
    try:
        project = _get_default_project(db)
        root = ensure_project_root_folder(db, project.id)
        root.is_deleted = 0
        root.updated_by = OPERATOR
        root.updated_at = _now_bjt()
        db.flush()

        folders_by_key: dict[str, ProjectFolder] = {}
        for spec in FOLDER_SPECS:
            folder, action = _ensure_folder(db, project=project, root=root, spec=spec)
            folders_by_key[spec["key"]] = folder
            result["folders"].append({"path": folder.path, "id": folder.id, "action": action})
            _log_sample_operation(
                db,
                project_id=project.id,
                op_type="写入样本目录",
                target_id=folder.id,
                target_name=folder.path,
                message=f"{SAMPLE_MARK}目录 {folder.path}: {action}",
                params={"path": folder.path, "action": action},
            )

        users_by_name: dict[str, UserAccount] = {}
        for spec in USER_SPECS:
            user, action, generated_password = _ensure_user(db, spec)
            users_by_name[user.username] = user
            result["users"].append({"username": user.username, "id": user.id, "role": user.role, "status": user.status, "action": action})
            if generated_password:
                credentials.append({"username": user.username, "password": generated_password})
            _log_sample_operation(
                db,
                project_id=project.id,
                op_type="写入测试账号",
                target_id=user.id,
                target_name=user.username,
                message=f"{SAMPLE_MARK}账号 {user.username}: {action}",
                params={"username": user.username, "action": action, "password_written_to_docs": False},
            )

        for spec in PERMISSION_SPECS:
            user = users_by_name[spec["username"]]
            folder = folders_by_key[spec["folder_key"]]
            permission = upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=spec["actions"],
                operator=OPERATOR,
                remark=f"{SAMPLE_MARK}授权",
            )
            result["permissions"].append({
                "id": permission.id,
                "username": user.username,
                "folder_path": folder.path,
                "actions": list(spec["actions"]),
                "action": "upserted",
            })
            _log_sample_operation(
                db,
                project_id=project.id,
                op_type="写入文件夹授权",
                target_id=permission.id,
                target_name=f"{user.username}:{folder.path}",
                message=f"{SAMPLE_MARK}授权 {user.username} -> {folder.path}",
                params={"username": user.username, "folder_path": folder.path, "actions": list(spec["actions"])},
            )

        for spec in _primary_memory_specs(db):
            memory, action = _ensure_memory(db, project_id=project.id, spec=spec)
            result["project_memory"].append({
                "id": memory.id,
                "memory_type": memory.memory_type,
                "memory_key": memory.memory_key,
                "memory_value": memory.memory_value,
                "action": action,
            })
            _log_sample_operation(
                db,
                project_id=project.id,
                op_type="写入项目记忆",
                target_id=memory.id,
                target_name=f"{memory.memory_type}:{memory.memory_key}",
                message=f"{SAMPLE_MARK}项目记忆 {memory.memory_type}:{memory.memory_key}: {action}",
                params={"memory_type": memory.memory_type, "memory_key": memory.memory_key, "action": action},
            )

        db.commit()
        _write_credentials(credentials_path, credentials)
        result["credentials_written"] = bool(credentials)
        result["action_counts"] = {
            "folders": _counts_by_action(result["folders"]),
            "users": _counts_by_action(result["users"]),
            "permissions": _counts_by_action(result["permissions"]),
            "project_memory": _counts_by_action(result["project_memory"]),
        }
        result["post_readiness"] = analyze_database(db_path)
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
        engine.dispose()


def rollback_samples(
    db_path: Path = DEFAULT_DB_PATH,
    *,
    confirm_user_approved: bool = False,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    if not confirm_user_approved:
        raise RuntimeError("Refusing to roll back samples without --confirm-user-approved.")
    db_path = db_path.expanduser().resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"platform database not found: {db_path}")

    backup_path = _create_sqlite_backup(
        db_path,
        backup_dir or db_path.parent / "project-deliverable-sample-backups",
        prefix="platform-before-rollback-samples",
    )
    db, engine = _connect_session(db_path)
    result: dict[str, Any] = {
        "mode": "rollback",
        "writes_database": True,
        "db_path": str(db_path),
        "backup_path": str(backup_path),
        "users_disabled": [],
        "permissions_disabled": [],
        "folders_deleted": [],
        "project_memory_deleted": [],
    }
    try:
        project = ensure_default_project(db)
        usernames = [spec["username"] for spec in USER_SPECS]
        users = db.query(UserAccount).filter(UserAccount.username.in_(usernames)).all()
        user_ids = {str(user.id) for user in users}

        memories = db.query(ProjectMemoryEntry).filter(
            ProjectMemoryEntry.project_id == project.id,
            ProjectMemoryEntry.is_deleted == 0,
            ProjectMemoryEntry.created_by == OPERATOR,
        ).all()
        for memory in memories:
            memory.is_deleted = 1
            memory.status = "disabled"
            memory.updated_by = OPERATOR
            memory.updated_at = _now_bjt()
            result["project_memory_deleted"].append({"id": memory.id, "memory_type": memory.memory_type, "memory_key": memory.memory_key})

        if user_ids:
            permissions = db.query(ProjectFolderPermission).filter(
                ProjectFolderPermission.project_id == project.id,
                ProjectFolderPermission.subject_type == "user",
                ProjectFolderPermission.subject_id.in_(user_ids),
                ProjectFolderPermission.is_deleted == 0,
            ).all()
            for permission in permissions:
                permission.is_deleted = 1
                permission.status = "disabled"
                permission.updated_by = OPERATOR
                permission.updated_at = _now_bjt()
                result["permissions_disabled"].append({"id": permission.id, "subject_id": permission.subject_id})

        for spec in FOLDER_SPECS:
            folder = db.query(ProjectFolder).filter(
                ProjectFolder.project_id == project.id,
                ProjectFolder.path == spec["path"],
                ProjectFolder.is_deleted == 0,
                ProjectFolder.created_by == OPERATOR,
            ).first()
            if folder:
                folder.is_deleted = 1
                folder.updated_by = OPERATOR
                folder.updated_at = _now_bjt()
                result["folders_deleted"].append({"id": folder.id, "path": folder.path})

        for user in users:
            user.status = "disabled"
            user.updated_at = _now_bjt()
            result["users_disabled"].append({"id": user.id, "username": user.username})

        db.add(
            SystemOperationLog(
                project_id=project.id,
                operation_type="回滚验收样本",
                operation_module="项目化验收样本",
                target_name="codex_*",
                operation_status="success",
                operation_message=f"{SAMPLE_MARK}回滚：禁用账号、授权、目录和测试项目记忆",
                request_method="TOOL",
                request_path="backend/tools/project_deliverable_apply_samples.py",
                request_params_json=_safe_json_params({
                "users": result["users_disabled"],
                "permissions": result["permissions_disabled"],
                "folders": result["folders_deleted"],
                "project_memory": result["project_memory_deleted"],
                }),
                operator_user=OPERATOR,
            )
        )
        db.commit()
        result["post_readiness"] = analyze_database(db_path)
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
        engine.dispose()


def build_dry_run(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    report = analyze_database(db_path)
    return {
        "mode": "dry-run",
        "writes_database": False,
        "db_path": str(db_path.expanduser().resolve()),
        "current_delivery_ready": report.get("delivery_ready"),
        "confirm_required_gaps": report.get("confirm_required_gaps") or [],
        "planned_folders": [spec["path"] for spec in FOLDER_SPECS],
        "planned_users": [spec["username"] for spec in USER_SPECS],
        "planned_permissions": [
            {
                "username": spec["username"],
                "folder_key": spec["folder_key"],
                "actions": list(spec["actions"]),
            }
            for spec in PERMISSION_SPECS
        ],
        "planned_memory_source": "first enabled table_config and first non-id field_config",
    }


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Projectized Delivery Sample Apply",
        "",
        f"- Mode: `{result['mode']}`",
        f"- Writes database: `{result['writes_database']}`",
        f"- Database: `{result['db_path']}`",
    ]
    if result.get("backup_path"):
        lines.append(f"- Backup: `{result['backup_path']}`")
    if result.get("credentials_written"):
        lines.append(f"- Credentials: `{result['credentials_path']}`")
    lines.extend(["", "## Result", "", "```json"])
    redacted = json.loads(json.dumps(result, ensure_ascii=False, default=str))
    if "post_readiness" in redacted:
        redacted["post_readiness"] = {
            "delivery_ready": redacted["post_readiness"].get("delivery_ready"),
            "confirm_required_gaps": redacted["post_readiness"].get("confirm_required_gaps"),
            "counts": redacted["post_readiness"].get("counts"),
        }
    lines.append(json.dumps(redacted, ensure_ascii=False, indent=2))
    lines.extend(["```", ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply confirmed projectized delivery samples.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--mode", choices=("dry-run", "apply", "rollback"), default="dry-run")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--confirm-user-approved", action="store_true", help="Required for apply or rollback.")
    parser.add_argument("--backup-dir", type=Path, default=None, help="Directory for pre-change SQLite backups.")
    parser.add_argument("--credentials-path", type=Path, default=None, help="Ignored local JSON file for newly generated sample passwords.")
    args = parser.parse_args()

    if args.mode == "apply":
        result = apply_samples(
            args.db,
            confirm_user_approved=args.confirm_user_approved,
            backup_dir=args.backup_dir,
            credentials_path=args.credentials_path,
        )
    elif args.mode == "rollback":
        result = rollback_samples(
            args.db,
            confirm_user_approved=args.confirm_user_approved,
            backup_dir=args.backup_dir,
        )
    else:
        result = build_dry_run(args.db)

    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(render_markdown(result), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
