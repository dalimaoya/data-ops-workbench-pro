"""Read-only projectized delivery readiness report.

The tool inspects the platform SQLite database through a read-only connection.
It reports whether the current local sample data can support project-space,
folder-permission, project-memory, and form-fill acceptance checks without
reading secrets or business table rows.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote


DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "platform.db"
PLANNED_FOLDER_PATHS = ("/住建局", "/城管局")
PLANNED_USERNAMES = (
    "codex_form_manager",
    "codex_filler_zhujian",
    "codex_filler_chengguan",
    "codex_reviewer_zhujian",
    "codex_writeback_zhujian",
    "codex_no_scope",
)
SAFE_PLAN_ACTIONS = {
    "create_folder",
    "create_or_enable_user",
    "grant_folder_actions",
    "leave_without_grants",
    "create_manual_project_memory",
}
CONFIRMATION_GATES = (
    "用户明确允许创建或启用 codex_* 测试账号，且账号密码只通过用户管理或正式 API 设置。",
    "用户明确允许在默认项目下创建 /住建局 和 /城管局 两个业务目录。",
    "用户明确允许写入文件夹授权规则，并保留 codex_no_scope 为空授权。",
    "用户明确允许新增 manual 项目记忆样本。",
    "真实回写、恢复、DDL、敏感备份下载和批量插件状态修改仍需另行确认。",
)
ACCEPTANCE_CHECKS = (
    "重新运行 readiness 工具，真实样本应从 NOT READY 变为 READY。",
    "codex_no_scope 登录后应看不到项目目录资源和填报任务。",
    "住建局填报员只能看到 /住建局 范围的填报任务、提交和本人记录。",
    "城管局填报员只能看到 /城管局 范围的填报任务、提交和本人记录。",
    "住建局审核员只能审核 /住建局 范围提交，不能跨目录审核。",
    "仅 writeback 账号只能进入回写相关读侧链路，不应被引导新建填报提交。",
    "项目记忆上下文应命中 manual 表别名、字段别名和导入映射，manual 优先级高于 accepted_ai。",
    "创建、授权和项目记忆变更应进入日志审计，并带项目归属。",
)


@dataclass(frozen=True)
class ReadinessCheck:
    key: str
    label: str
    status: str
    current: str
    detail: str
    confirm_required: bool = False


@dataclass(frozen=True)
class SamplePlanItem:
    key: str
    action: str
    target: str
    reason: str
    confirmation_required: bool = True


def _readonly_connect(db_path: Path) -> sqlite3.Connection:
    resolved = db_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"platform database not found: {resolved}")
    uri = f"file:{quote(str(resolved), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, table: str, where: str = "1 = 1") -> int:
    if not _table_exists(conn, table):
        return 0
    row = conn.execute(f"SELECT COUNT(*) AS value FROM {table} WHERE {where}").fetchone()
    return int(row["value"] if row else 0)


def _group_count(conn: sqlite3.Connection, table: str, column: str, where: str = "1 = 1") -> dict[str, int]:
    if not _table_exists(conn, table):
        return {}
    rows = conn.execute(
        f"SELECT {column} AS key, COUNT(*) AS value FROM {table} WHERE {where} GROUP BY {column}"
    ).fetchall()
    return {str(row["key"] or "unknown"): int(row["value"]) for row in rows}


def _sample_values(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    where: str = "1 = 1",
    *,
    limit: int = 5,
) -> list[str]:
    if not _table_exists(conn, table):
        return []
    rows = conn.execute(
        f"SELECT {column} AS value FROM {table} WHERE {where} ORDER BY id ASC LIMIT ?",
        (limit,),
    ).fetchall()
    return [str(row["value"]) for row in rows if row["value"] is not None]


def _all_values(conn: sqlite3.Connection, table: str, column: str, where: str = "1 = 1") -> list[str]:
    if not _table_exists(conn, table):
        return []
    rows = conn.execute(
        f"SELECT {column} AS value FROM {table} WHERE {where} ORDER BY {column} ASC"
    ).fetchall()
    return [str(row["value"]) for row in rows if row["value"] is not None]


def _memory_signatures(conn: sqlite3.Connection) -> list[str]:
    if not _table_exists(conn, "project_memory_entry"):
        return []
    rows = conn.execute(
        """
        SELECT memory_type, memory_key
        FROM project_memory_entry
        WHERE is_deleted = 0 AND status <> 'disabled'
        ORDER BY memory_type ASC, memory_key ASC
        """
    ).fetchall()
    return [
        f"{row['memory_type']}:{row['memory_key']}"
        for row in rows
        if row["memory_type"] and row["memory_key"]
    ]


def _managed_table_candidates(conn: sqlite3.Connection, *, limit: int = 3) -> list[dict[str, Any]]:
    if not (_table_exists(conn, "table_config") and _table_exists(conn, "field_config")):
        return []
    rows = conn.execute(
        """
        SELECT id, table_name, table_alias
        FROM table_config
        WHERE is_deleted = 0 AND status = 'enabled'
        ORDER BY id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    for row in rows:
        field_rows = conn.execute(
            """
            SELECT field_name, field_alias
            FROM field_config
            WHERE table_config_id = ? AND COALESCE(is_primary_key, 0) = 0
            ORDER BY field_order_no ASC, id ASC
            LIMIT 3
            """,
            (row["id"],),
        ).fetchall()
        candidates.append({
            "table_config_id": int(row["id"]),
            "table_name": str(row["table_name"] or ""),
            "table_alias": str(row["table_alias"] or ""),
            "fields": [
                {
                    "field_name": str(field["field_name"] or ""),
                    "field_alias": str(field["field_alias"] or ""),
                }
                for field in field_rows
            ],
        })
    return candidates


def _check(
    key: str,
    label: str,
    passed: bool,
    current: str,
    detail: str,
    *,
    confirm_required: bool = False,
) -> ReadinessCheck:
    return ReadinessCheck(
        key=key,
        label=label,
        status="pass" if passed else "gap",
        current=current,
        detail=detail,
        confirm_required=(not passed) and confirm_required,
    )


def analyze_database(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    with _readonly_connect(db_path) as conn:
        counts = {
            "projects": _count(conn, "project_space", "is_deleted = 0 AND status = 'enabled'"),
            "folders": _count(conn, "project_folder", "is_deleted = 0"),
            "non_root_folders": _count(conn, "project_folder", "is_deleted = 0 AND COALESCE(path, '/') <> '/'"),
            "enabled_users": _count(conn, "user_account", "status = 'enabled'"),
            "non_superadmin_users": _count(conn, "user_account", "status = 'enabled' AND role <> 'superadmin'"),
            "folder_permissions": _count(
                conn,
                "project_folder_permission",
                "is_deleted = 0 AND status = 'enabled'",
            ),
            "project_memory_entries": _count(
                conn,
                "project_memory_entry",
                "is_deleted = 0 AND status = 'confirmed'",
            ),
            "enabled_datasources": _count(conn, "datasource_config", "is_deleted = 0 AND status = 'enabled'"),
            "enabled_tables": _count(conn, "table_config", "is_deleted = 0 AND status = 'enabled'"),
            "enabled_forms": _count(conn, "project_form", "is_deleted = 0 AND status = 'enabled'"),
            "running_tasks": _count(conn, "form_fill_task", "is_deleted = 0 AND status = 'running'"),
            "form_submissions": _count(conn, "form_submission", "is_deleted = 0"),
            "table_backups": _count(conn, "table_backup_version", "storage_status = 'valid'"),
            "operation_logs": _count(conn, "system_operation_log"),
            "export_tasks": _count(conn, "export_task"),
            "import_logs": _count(conn, "import_task_log"),
            "writeback_logs": _count(conn, "writeback_log"),
        }
        role_counts = _group_count(conn, "user_account", "role", "status = 'enabled'")
        memory_type_counts = _group_count(
            conn,
            "project_memory_entry",
            "memory_type",
            "is_deleted = 0 AND status = 'confirmed'",
        )
        submission_status_counts = _group_count(
            conn,
            "form_submission",
            "status",
            "is_deleted = 0",
        )
        operation_modules = _group_count(conn, "system_operation_log", "operation_module")
        folder_samples = _sample_values(conn, "project_folder", "path", "is_deleted = 0")
        table_samples = _sample_values(conn, "table_config", "table_name", "is_deleted = 0 AND status = 'enabled'")
        managed_table_candidates = _managed_table_candidates(conn)
        preflight_context = {
            "planned_existing_usernames": [
                value
                for value in PLANNED_USERNAMES
                if value in set(_all_values(conn, "user_account", "username"))
            ],
            "planned_existing_folder_paths": [
                value
                for value in PLANNED_FOLDER_PATHS
                if value in set(_all_values(conn, "project_folder", "path", "is_deleted = 0"))
            ],
            "existing_memory_signatures": _memory_signatures(conn),
        }

    job_log_count = counts["export_tasks"] + counts["import_logs"] + counts["writeback_logs"]
    checks = [
        _check(
            "project_space",
            "Project space baseline",
            counts["projects"] >= 1,
            f"{counts['projects']} enabled project(s)",
            "At least one enabled project is required for global project context.",
        ),
        _check(
            "multi_folder",
            "Multi-folder acceptance sample",
            counts["non_root_folders"] >= 2,
            f"{counts['folders']} folder(s), {counts['non_root_folders']} non-root folder(s)",
            "Create at least two business folders to verify department or folder isolation.",
            confirm_required=True,
        ),
        _check(
            "non_superadmin_users",
            "Non-superadmin role sample",
            counts["non_superadmin_users"] >= 1,
            f"{counts['non_superadmin_users']} enabled non-superadmin user(s)",
            "Need filler, reviewer, writeback, or no-scope users to prove folder permission boundaries.",
            confirm_required=True,
        ),
        _check(
            "folder_permissions",
            "Folder permission grants",
            counts["folder_permissions"] >= 1,
            f"{counts['folder_permissions']} enabled grant(s)",
            "Need user or role grants to verify scoped actions and empty authorization behavior.",
            confirm_required=True,
        ),
        _check(
            "project_memory",
            "Project memory sample",
            counts["project_memory_entries"] >= 1,
            f"{counts['project_memory_entries']} confirmed memory item(s)",
            "Need manual memory samples for table alias, field alias, or import mapping recognition.",
            confirm_required=True,
        ),
        _check(
            "data_assets",
            "Datasource and managed table samples",
            counts["enabled_datasources"] >= 1 and counts["enabled_tables"] >= 1,
            f"{counts['enabled_datasources']} datasource(s), {counts['enabled_tables']} table(s)",
            "Need at least one enabled datasource and managed table for data maintenance acceptance.",
        ),
        _check(
            "form_fill_chain",
            "Form-fill chain samples",
            counts["enabled_forms"] >= 1 and counts["running_tasks"] >= 1 and counts["form_submissions"] >= 1,
            (
                f"{counts['enabled_forms']} form(s), {counts['running_tasks']} running task(s), "
                f"{counts['form_submissions']} submission(s)"
            ),
            "Need enabled form, running task, and submission samples for read-side form-fill checks.",
        ),
        _check(
            "audit_logs",
            "Audit and job log samples",
            counts["operation_logs"] >= 1 and job_log_count >= 1,
            f"{counts['operation_logs']} operation log(s), {job_log_count} import/export/writeback log(s)",
            "Need audit and job logs to verify log-center filtering and traceability.",
        ),
        _check(
            "backup_versions",
            "Backup version samples",
            counts["table_backups"] >= 1,
            f"{counts['table_backups']} valid backup version(s)",
            "Need backup versions for rollback list/detail read-side acceptance.",
        ),
    ]

    return {
        "db_path": str(db_path.expanduser().resolve()),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "delivery_ready": all(item.status == "pass" for item in checks),
        "counts": counts,
        "role_counts": role_counts,
        "memory_type_counts": memory_type_counts,
        "submission_status_counts": submission_status_counts,
        "operation_modules": operation_modules,
        "folder_samples": folder_samples,
        "table_samples": table_samples,
        "managed_table_candidates": managed_table_candidates,
        "preflight_context": preflight_context,
        "checks": [asdict(item) for item in checks],
        "confirm_required_gaps": [item.key for item in checks if item.confirm_required],
    }


def build_sample_plan(report: dict[str, Any]) -> dict[str, Any]:
    """Build a reviewable real-sample plan without producing executable SQL."""
    if report.get("delivery_ready"):
        plan = {
            "plan_status": "not_needed",
            "execution_mode": "proposal_only",
            "writes_database": False,
            "summary": "Current real samples already satisfy the projectized delivery readiness checks.",
            "folders": [],
            "users": [],
            "permissions": [],
            "project_memory": [],
            "confirmation_questions": [],
            "rollback_notes": [],
        }
        plan["preflight"] = build_plan_preflight(report, plan)
        plan["confirmation_package"] = build_confirmation_package(plan)
        return plan

    table_candidates = report.get("managed_table_candidates") or []
    primary_table = table_candidates[0] if table_candidates else {}
    table_name = primary_table.get("table_name") or "target_table"
    table_alias = primary_table.get("table_alias") or "目标业务表"
    first_field = (primary_table.get("fields") or [{}])[0]
    field_name = first_field.get("field_name") or "dept_code"
    field_alias = first_field.get("field_alias") or "部门编码"

    folders = [
        SamplePlanItem(
            key="folder_housing",
            action="create_folder",
            target="/住建局",
            reason="用于验证同一项目下部门目录隔离和住建局范围填报。",
        ),
        SamplePlanItem(
            key="folder_city_admin",
            action="create_folder",
            target="/城管局",
            reason="用于和住建局形成对照，验证跨目录不可见和跨目录审核拦截。",
        ),
    ] if "multi_folder" in report.get("confirm_required_gaps", []) else []

    users = [
        SamplePlanItem(
            key="form_manager",
            action="create_or_enable_user",
            target="codex_form_manager / operator",
            reason="用于创建和维护项目填报表单、任务，不授予平台管理员权限。",
        ),
        SamplePlanItem(
            key="filler_a",
            action="create_or_enable_user",
            target="codex_filler_zhujian / operator",
            reason="住建局填报员，只验证本目录填报和本人提交隔离。",
        ),
        SamplePlanItem(
            key="filler_b",
            action="create_or_enable_user",
            target="codex_filler_chengguan / operator",
            reason="城管局填报员，用于跨目录隔离对照。",
        ),
        SamplePlanItem(
            key="reviewer_a",
            action="create_or_enable_user",
            target="codex_reviewer_zhujian / operator",
            reason="住建局审核员，用于验证只审核本目录提交。",
        ),
        SamplePlanItem(
            key="writeback_a",
            action="create_or_enable_user",
            target="codex_writeback_zhujian / operator",
            reason="住建局回写员，用于验证仅 writeback 可见态和回写前置链路。",
        ),
        SamplePlanItem(
            key="no_scope",
            action="create_or_enable_user",
            target="codex_no_scope / operator",
            reason="空授权账号，用于验证项目目录无授权时不可见。",
        ),
    ] if "non_superadmin_users" in report.get("confirm_required_gaps", []) else []

    permissions = [
        SamplePlanItem(
            key="perm_manager_all",
            action="grant_folder_actions",
            target="codex_form_manager -> /住建局,/城管局: view,manage_form",
            reason="允许表单管理员在两个目录创建表单任务，同时不授予回写或恢复。",
        ),
        SamplePlanItem(
            key="perm_filler_a",
            action="grant_folder_actions",
            target="codex_filler_zhujian -> /住建局: view,fill,submit",
            reason="验证住建局填报员只能填写和查看自己范围。",
        ),
        SamplePlanItem(
            key="perm_filler_b",
            action="grant_folder_actions",
            target="codex_filler_chengguan -> /城管局: view,fill,submit",
            reason="验证城管局填报员与住建局互相隔离。",
        ),
        SamplePlanItem(
            key="perm_reviewer_a",
            action="grant_folder_actions",
            target="codex_reviewer_zhujian -> /住建局: view,approve",
            reason="验证审核员只能审核授权目录提交。",
        ),
        SamplePlanItem(
            key="perm_writeback_a",
            action="grant_folder_actions",
            target="codex_writeback_zhujian -> /住建局: writeback",
            reason="验证仅 writeback 用户可读回写相关对象，但不会被引导新建提交。",
        ),
        SamplePlanItem(
            key="perm_no_scope",
            action="leave_without_grants",
            target="codex_no_scope",
            reason="刻意不授权，用于验收空授权不可见。",
        ),
    ] if "folder_permissions" in report.get("confirm_required_gaps", []) else []

    project_memory = [
        SamplePlanItem(
            key="memory_table_alias",
            action="create_manual_project_memory",
            target=f"table_alias: {table_name} => {table_alias}",
            reason="验证 AI/智能导入识别时优先使用人工表别名记忆。",
        ),
        SamplePlanItem(
            key="memory_field_alias",
            action="create_manual_project_memory",
            target=f"field_alias: {field_name} => {field_alias}",
            reason="验证字段别名识别、智能导入字段映射和人工记忆优先级。",
        ),
        SamplePlanItem(
            key="memory_import_mapping",
            action="create_manual_project_memory",
            target=f'import_mapping: {field_alias} => {{"target_field":"{field_name}"}}',
            reason="验证导入表头到目标字段的项目记忆映射。",
        ),
    ] if "project_memory" in report.get("confirm_required_gaps", []) else []

    confirmation_questions = [
        "是否允许在真实平台创建或启用上述 codex_* 测试账号？账号初始密码应通过用户管理或正式 API 设置，不写入文档。",
        "是否允许在默认项目下创建 /住建局 和 /城管局 两个业务目录？",
        "是否允许写入上述文件夹授权规则，并保留 codex_no_scope 为空授权？",
        "是否允许新增少量 manual 项目记忆，用于 AI 字段识别、表别名识别和导入映射验收？",
        "是否允许后续执行非破坏性导出下载、回写预演、备份创建？真实回写、恢复、DDL 仍需单独确认。",
    ]
    rollback_notes = [
        "账号样本：可禁用 codex_* 测试账号；不要删除真实业务账号。",
        "目录样本：若目录下没有真实业务资源，可软删除测试目录；若已绑定资源，先迁移或解除绑定。",
        "授权样本：可按 subject_id 删除或禁用 codex_* 相关授权。",
        "项目记忆样本：可按 created_by/operator 或 memory_key 删除测试记忆；manual 业务记忆需人工复核后再删。",
        "执行任何真实清理前先创建系统备份，并记录操作日志。",
    ]

    plan = {
        "plan_status": "confirmation_required",
        "execution_mode": "proposal_only",
        "writes_database": False,
        "summary": "Current real samples are not ready. The items below are a review plan only and must not be applied without user confirmation.",
        "folders": [asdict(item) for item in folders],
        "users": [asdict(item) for item in users],
        "permissions": [asdict(item) for item in permissions],
        "project_memory": [asdict(item) for item in project_memory],
        "confirmation_questions": confirmation_questions,
        "rollback_notes": rollback_notes,
    }
    plan["preflight"] = build_plan_preflight(report, plan)
    plan["confirmation_package"] = build_confirmation_package(plan)
    return plan


def _planned_memory_signatures(plan: dict[str, Any]) -> list[str]:
    signatures: list[str] = []
    for item in plan.get("project_memory") or []:
        target = str(item.get("target") or "")
        if ":" not in target or "=>" not in target:
            continue
        memory_type, rest = target.split(":", 1)
        memory_key = rest.split("=>", 1)[0].strip()
        if memory_type.strip() and memory_key:
            signatures.append(f"{memory_type.strip()}:{memory_key}")
    return signatures


def _check_preflight(key: str, passed: bool, detail: str, conflicts: list[str] | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "status": "pass" if passed else "conflict",
        "detail": detail,
        "conflicts": conflicts or [],
    }


def build_plan_preflight(report: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Check whether the proposal has naming conflicts in the current DB.

    This is still read-only. A conflict means a future confirmed run should
    reuse, rename, or explicitly handle that object instead of blindly creating
    another sample.
    """
    context = report.get("preflight_context") or {}
    existing_usernames = set(context.get("planned_existing_usernames") or [])
    existing_folder_paths = set(context.get("planned_existing_folder_paths") or [])
    existing_memory_signatures = set(context.get("existing_memory_signatures") or [])

    planned_usernames = {
        str(item.get("target") or "").split(" / ", 1)[0]
        for item in plan.get("users") or []
        if item.get("target")
    }
    planned_folder_paths = {
        str(item.get("target") or "")
        for item in plan.get("folders") or []
        if item.get("target")
    }
    planned_memory_signatures = set(_planned_memory_signatures(plan))
    planned_actions = {
        str(item.get("action") or "")
        for section in ("folders", "users", "permissions", "project_memory")
        for item in (plan.get(section) or [])
    }

    user_conflicts = sorted(planned_usernames.intersection(existing_usernames))
    folder_conflicts = sorted(planned_folder_paths.intersection(existing_folder_paths))
    memory_conflicts = sorted(planned_memory_signatures.intersection(existing_memory_signatures))
    unsafe_actions = sorted(action for action in planned_actions if action not in SAFE_PLAN_ACTIONS)

    checks = [
        _check_preflight(
            "proposal_only",
            plan.get("execution_mode") == "proposal_only" and plan.get("writes_database") is False,
            "Plan is review-only and does not write the database.",
        ),
        _check_preflight(
            "folder_path_conflicts",
            not folder_conflicts,
            "Planned folder paths do not already exist.",
            folder_conflicts,
        ),
        _check_preflight(
            "username_conflicts",
            not user_conflicts,
            "Planned usernames do not already exist.",
            user_conflicts,
        ),
        _check_preflight(
            "project_memory_conflicts",
            not memory_conflicts,
            "Planned memory type/key pairs do not already exist.",
            memory_conflicts,
        ),
        _check_preflight(
            "safe_action_set",
            not unsafe_actions,
            "Plan only contains sample creation, grant, or leave-empty actions.",
            unsafe_actions,
        ),
    ]
    return {
        "status": "clear" if all(item["status"] == "pass" for item in checks) else "conflict",
        "checks": checks,
    }


def _plan_section_count(plan: dict[str, Any], key: str) -> int:
    return len(plan.get(key) or [])


def build_confirmation_package(plan: dict[str, Any]) -> dict[str, Any]:
    """Describe the human-approved sample run without creating an executor."""
    if plan.get("plan_status") == "not_needed":
        return {
            "status": "not_required",
            "requires_user_confirmation": False,
            "summary": "Current samples already pass readiness; no real-sample creation package is required.",
            "gates": [],
            "execution_order": [],
            "acceptance_checks": [],
            "rollback_order": [],
        }

    execution_order = [
        {
            "phase": "backup_before_changes",
            "action": "create_system_backup",
            "item_count": 1,
            "detail": "在任何真实样本写入前先创建系统备份，并记录备份编号。",
        },
        {
            "phase": "folders",
            "action": "create_or_reuse_business_folders",
            "item_count": _plan_section_count(plan, "folders"),
            "detail": "创建或复用 /住建局、/城管局；若预检冲突，先确认复用、改名或跳过。",
        },
        {
            "phase": "users",
            "action": "create_or_enable_test_users",
            "item_count": _plan_section_count(plan, "users"),
            "detail": "创建或启用 codex_* operator 测试账号；密码不得写入文档或计划输出。",
        },
        {
            "phase": "permissions",
            "action": "grant_folder_actions",
            "item_count": _plan_section_count(plan, "permissions"),
            "detail": "写入文件夹授权矩阵，并保持 codex_no_scope 无任何授权。",
        },
        {
            "phase": "project_memory",
            "action": "create_manual_project_memory",
            "item_count": _plan_section_count(plan, "project_memory"),
            "detail": "新增 manual 项目记忆样本；若同键记忆已存在，先确认覆盖、保留或新建策略。",
        },
        {
            "phase": "readiness_verification",
            "action": "rerun_readiness_report",
            "item_count": 1,
            "detail": "写入完成后重新运行 readiness 工具和角色验收，不通过则停止后续高风险演示动作。",
        },
    ]
    rollback_order = [
        {
            "phase": "project_memory",
            "action": "disable_or_remove_test_memory",
            "detail": "按 memory_key/source_type/operator 复核后清理测试记忆，manual 业务记忆不能误删。",
        },
        {
            "phase": "permissions",
            "action": "disable_test_grants",
            "detail": "按 codex_* subject_id 删除或禁用测试授权。",
        },
        {
            "phase": "folders",
            "action": "soft_delete_empty_test_folders",
            "detail": "仅在目录未绑定真实资源时软删除；已绑定资源时先迁移或解除绑定。",
        },
        {
            "phase": "users",
            "action": "disable_test_users",
            "detail": "禁用 codex_* 测试账号；不要删除或改动真实业务账号。",
        },
        {
            "phase": "post_rollback_verification",
            "action": "rerun_readiness_and_audit_checks",
            "detail": "回滚后重新运行 readiness 工具并检查日志审计，确认没有残留高风险授权。",
        },
    ]
    return {
        "status": "blocked_until_user_confirmation",
        "requires_user_confirmation": True,
        "summary": "This is a human-reviewed confirmation package only; it must not be treated as an executable migration.",
        "gates": list(CONFIRMATION_GATES),
        "execution_order": execution_order,
        "acceptance_checks": list(ACCEPTANCE_CHECKS),
        "rollback_order": rollback_order,
    }


def render_markdown(report: dict[str, Any]) -> str:
    status_label = "READY" if report["delivery_ready"] else "NOT READY"
    lines = [
        "# Projectized Delivery Readiness",
        "",
        f"- Database: `{report['db_path']}`",
        f"- Generated at: `{report['generated_at']}`",
        f"- Overall: **{status_label}**",
        "",
        "## Checks",
        "",
        "| Check | Status | Current | Detail |",
        "|---|---|---:|---|",
    ]
    for item in report["checks"]:
        mark = "PASS" if item["status"] == "pass" else "GAP"
        detail = item["detail"]
        if item["confirm_required"]:
            detail += " User confirmation is required before changing real samples."
        lines.append(f"| {item['label']} | {mark} | {item['current']} | {detail} |")

    lines.extend([
        "",
        "## Sample Counts",
        "",
        "```json",
        json.dumps(report["counts"], ensure_ascii=False, indent=2),
        "```",
        "",
        "## Distribution",
        "",
        "```json",
        json.dumps(
            {
                "role_counts": report["role_counts"],
                "memory_type_counts": report["memory_type_counts"],
                "submission_status_counts": report["submission_status_counts"],
                "operation_modules": report["operation_modules"],
                "folder_samples": report["folder_samples"],
                "table_samples": report["table_samples"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "## Safety Notes",
        "",
        "- This report uses a SQLite read-only connection.",
        "- It does not read password hashes, datasource passwords, AI keys, webhook secrets, or business table rows.",
        "- Missing real demo samples such as users, folder grants, folders, and project memory should only be created after user confirmation.",
    ])
    return "\n".join(lines) + "\n"


def render_sample_plan_markdown(plan: dict[str, Any]) -> str:
    lines = [
        "# Real Sample Preparation Plan",
        "",
        f"- Plan status: **{plan['plan_status']}**",
        f"- Execution mode: `{plan['execution_mode']}`",
        f"- Writes database: `{plan['writes_database']}`",
        "",
        plan["summary"],
        "",
    ]
    preflight = plan.get("preflight") or {}
    lines.extend(["## Preflight", ""])
    lines.append(f"- Status: **{preflight.get('status', 'unknown')}**")
    checks = preflight.get("checks") or []
    if checks:
        lines.extend(["", "| Check | Status | Detail | Conflicts |", "|---|---|---|---|"])
        for item in checks:
            conflicts = ", ".join(item.get("conflicts") or [])
            lines.append(f"| {item['key']} | {item['status']} | {item['detail']} | {conflicts or '-'} |")
        lines.append("")

    confirmation_package = plan.get("confirmation_package") or {}
    lines.extend(["## Confirmation Package", ""])
    lines.append(f"- Status: **{confirmation_package.get('status', 'unknown')}**")
    lines.append(f"- Requires user confirmation: `{confirmation_package.get('requires_user_confirmation', False)}`")
    if confirmation_package.get("summary"):
        lines.extend(["", confirmation_package["summary"], ""])

    gates = confirmation_package.get("gates") or []
    lines.extend(["### Gates", ""])
    if gates:
        for index, gate in enumerate(gates, start=1):
            lines.append(f"{index}. {gate}")
    else:
        lines.append("No gates.")
    lines.append("")

    execution_order = confirmation_package.get("execution_order") or []
    lines.extend(["### Execution Order", ""])
    if execution_order:
        lines.extend(["| Phase | Action | Count | Detail |", "|---|---|---:|---|"])
        for item in execution_order:
            lines.append(
                f"| {item['phase']} | {item['action']} | {item.get('item_count', 0)} | {item['detail']} |"
            )
    else:
        lines.append("No execution order.")
    lines.append("")

    acceptance_checks = confirmation_package.get("acceptance_checks") or []
    lines.extend(["### Acceptance Checks", ""])
    if acceptance_checks:
        for index, check in enumerate(acceptance_checks, start=1):
            lines.append(f"{index}. {check}")
    else:
        lines.append("No acceptance checks.")
    lines.append("")

    rollback_order = confirmation_package.get("rollback_order") or []
    lines.extend(["### Rollback Order", ""])
    if rollback_order:
        lines.extend(["| Phase | Action | Detail |", "|---|---|---|"])
        for item in rollback_order:
            lines.append(f"| {item['phase']} | {item['action']} | {item['detail']} |")
    else:
        lines.append("No rollback order.")
    lines.append("")

    for title, key in (
        ("Folders", "folders"),
        ("Users", "users"),
        ("Folder Permissions", "permissions"),
        ("Project Memory", "project_memory"),
    ):
        lines.extend([f"## {title}", ""])
        items = plan.get(key) or []
        if not items:
            lines.extend(["No proposed changes for this section.", ""])
            continue
        lines.extend(["| Action | Target | Reason |", "|---|---|---|"])
        for item in items:
            lines.append(f"| {item['action']} | {item['target']} | {item['reason']} |")
        lines.append("")

    lines.extend(["## Confirmation Questions", ""])
    for index, question in enumerate(plan.get("confirmation_questions") or [], start=1):
        lines.append(f"{index}. {question}")
    if not plan.get("confirmation_questions"):
        lines.append("No confirmation questions.")
    lines.extend(["", "## Rollback Notes", ""])
    for note in plan.get("rollback_notes") or []:
        lines.append(f"- {note}")
    if not plan.get("rollback_notes"):
        lines.append("- No rollback notes.")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only projectized delivery readiness report.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--include-plan", action="store_true", help="Include a review-only real-sample preparation plan.")
    parser.add_argument("--plan-only", action="store_true", help="Only print the review-only real-sample preparation plan.")
    parser.add_argument("--fail-on-gap", action="store_true", help="Exit 1 when required samples are missing.")
    parser.add_argument(
        "--fail-on-plan-conflict",
        action="store_true",
        help="Exit 1 when the review-only sample plan preflight reports naming or action conflicts.",
    )
    args = parser.parse_args()

    report = analyze_database(args.db)
    plan = build_sample_plan(report) if (args.include_plan or args.plan_only) else None
    if args.format == "json":
        if args.plan_only:
            print(json.dumps(plan or build_sample_plan(report), ensure_ascii=False, indent=2))
        else:
            if plan is not None:
                report["sample_plan"] = plan
            print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.plan_only:
        print(render_sample_plan_markdown(plan or build_sample_plan(report)), end="")
    else:
        print(render_markdown(report), end="")
        if plan is not None:
            print()
            print(render_sample_plan_markdown(plan), end="")

    has_plan_conflict = bool(plan and (plan.get("preflight") or {}).get("status") == "conflict")
    if args.fail_on_gap and not report["delivery_ready"]:
        return 1
    if args.fail_on_plan_conflict and has_plan_conflict:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
