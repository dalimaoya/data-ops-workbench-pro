"""Local verification runner for projectized delivery checks.

The runner only executes repository-local checks. It does not create real
accounts, folders, permissions, project memory, backups, or business data.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = REPO_ROOT / "data" / "platform.db"


@dataclass(frozen=True)
class VerificationCommand:
    key: str
    description: str
    argv: list[str]
    required: bool = True


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def build_command_plan(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    include_frontend: bool = False,
    include_health: bool = False,
    include_ui: bool = False,
    health_url: str = "http://127.0.0.1:9590/api/health",
    app_base_url: str = "http://127.0.0.1:9590",
    fail_on_blocked: bool = False,
) -> list[VerificationCommand]:
    gate_args = [
        sys.executable,
        "backend/tools/project_deliverable_gate.py",
        "--db",
        _rel(db_path),
        "--format",
        "json",
    ]
    gate_args.append("--fail-on-blocked" if fail_on_blocked else "--fail-on-conflict")
    commands = [
        VerificationCommand(
            key="delivery_gate",
            description=(
                "一键只读门禁；默认只在预案冲突时失败，使用 --fail-on-blocked 可要求真实样本 READY。"
            ),
            argv=gate_args,
        ),
        VerificationCommand(
            key="gate_tests",
            description="验证一键只读门禁的 ready / blocked / conflict 状态和退出码。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_gate.py"],
        ),
        VerificationCommand(
            key="readiness_tests",
            description="验证 readiness 只读盘点、预案、冲突预检和确认包。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_readiness.py"],
        ),
        VerificationCommand(
            key="acceptance_tests",
            description="用临时 SQLite 平台库验证项目空间、文件夹授权、项目记忆和填报链路。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_acceptance.py"],
        ),
        VerificationCommand(
            key="apply_sample_tests",
            description="验证确认后真实样本执行器的 dry-run、apply 和 rollback 幂等边界。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_apply_samples.py"],
        ),
        VerificationCommand(
            key="role_verify_tests",
            description="验证真实样本角色边界只读验证器的通过与失败场景。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_role_verify.py"],
        ),
        VerificationCommand(
            key="ui_payload_tests",
            description="验证真实样本 UI 权限载荷验证器的通过与失败场景。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_ui_payload_verify.py"],
        ),
        VerificationCommand(
            key="ui_source_tests",
            description="验证前端页面权限源码门禁的通过与失败场景。",
            argv=[sys.executable, "backend/tests/test_project_deliverable_ui_source_verify.py"],
        ),
        VerificationCommand(
            key="ui_source_verify",
            description="只读验证填报管理按钮、提交弹窗和项目化路由守卫源码权限契约。",
            argv=[sys.executable, "backend/tools/project_deliverable_ui_source_verify.py", "--format", "json"],
        ),
        VerificationCommand(
            key="real_role_boundary",
            description="只读验证真实 codex_* 样本账号的目录动作矩阵、空授权和项目记忆可用性。",
            argv=[sys.executable, "backend/tools/project_deliverable_role_verify.py", "--db", _rel(db_path), "--format", "json"],
        ),
        VerificationCommand(
            key="folder_permission_tests",
            description="验证项目文件夹授权继承、角色上限和可见目录计算。",
            argv=[sys.executable, "backend/tests/test_project_folder_permissions.py"],
        ),
        VerificationCommand(
            key="project_memory_tests",
            description="验证项目记忆 CRUD、目录范围、人工记忆优先和权限过滤。",
            argv=[sys.executable, "backend/tests/test_project_memory.py"],
        ),
        VerificationCommand(
            key="data_maintenance_permission_tests",
            description="验证数据维护读写、导入导出、回写等表级项目权限边界。",
            argv=[sys.executable, "backend/tests/test_data_maintenance_project_permissions.py"],
        ),
        VerificationCommand(
            key="data_scene_permission_tests",
            description="验证场景版本读侧、编辑和恢复的项目文件夹权限边界。",
            argv=[sys.executable, "backend/tests/test_data_scene_project_permissions.py"],
        ),
        VerificationCommand(
            key="log_center_permission_tests",
            description="验证日志中心按项目、目录和目标表权限过滤。",
            argv=[sys.executable, "backend/tests/test_log_center.py"],
        ),
        VerificationCommand(
            key="ai_memory_tests",
            description="验证 AI 字段推荐和智能导入读取项目记忆。",
            argv=[sys.executable, "backend/tests/test_ai_suggest_project_memory.py"],
        ),
        VerificationCommand(
            key="smart_import_memory_tests",
            description="验证智能导入表匹配和字段映射使用项目记忆。",
            argv=[sys.executable, "backend/tests/test_smart_import_project_memory.py"],
        ),
        VerificationCommand(
            key="batch_onboarding_project_tests",
            description="验证多表纳管项目/目录绑定和项目记忆识别增强。",
            argv=[sys.executable, "backend/tests/test_batch_manage_onboarding_project.py"],
        ),
        VerificationCommand(
            key="dashboard_project_scope_tests",
            description="验证 Dashboard 指标按项目和表资源权限过滤。",
            argv=[sys.executable, "backend/tests/test_dashboard_project_scope.py"],
        ),
        VerificationCommand(
            key="core_project_audit_tests",
            description="验证核心模块审计日志携带项目归属。",
            argv=[sys.executable, "backend/tests/test_core_module_project_audit.py"],
        ),
        VerificationCommand(
            key="form_fill_tests",
            description="验证填报管理表单、任务、提交、审核、回写前置和权限链路。",
            argv=[sys.executable, "backend/tests/test_form_fill.py"],
        ),
        VerificationCommand(
            key="compileall",
            description="编译后端应用、测试和本地工具，检查 Python 语法错误。",
            argv=[sys.executable, "-m", "compileall", "-q", "backend/app", "backend/tests", "backend/tools"],
        ),
        VerificationCommand(
            key="diff_check",
            description="检查当前 diff 是否包含空白错误。",
            argv=["git", "diff", "--check"],
        ),
    ]
    if include_frontend:
        commands.append(VerificationCommand(
            key="frontend_build",
            description="构建前端产物；可能输出既有 chunk size warning。",
            argv=["npm", "--prefix", "frontend", "run", "build"],
        ))
    if include_ui:
        commands.append(VerificationCommand(
            key="ui_payload_verify",
            description="用真实 codex_* 样本账号只读验证前端权限载荷和空授权可见态。",
            argv=[
                sys.executable,
                "backend/tools/project_deliverable_ui_payload_verify.py",
                "--db",
                _rel(db_path),
                "--base-url",
                app_base_url,
                "--format",
                "json",
            ],
        ))
    if include_health:
        commands.append(VerificationCommand(
            key="health_check",
            description="检查本地运行服务健康状态；需要 9590 服务已启动。",
            argv=["curl", "-sS", health_url],
        ))
    return commands


def _tail(text: str, limit: int = 2000) -> str:
    if len(text) <= limit:
        return text
    return text[-limit:]


def run_commands(commands: Iterable[VerificationCommand]) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for command in commands:
        completed = subprocess.run(
            command.argv,
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        results.append({
            **asdict(command),
            "returncode": completed.returncode,
            "status": "pass" if completed.returncode == 0 else "fail",
            "stdout_tail": _tail(completed.stdout),
            "stderr_tail": _tail(completed.stderr),
        })
    return results


def build_report(
    results: list[dict[str, object]],
    *,
    db_path: Path = DEFAULT_DB_PATH,
    dry_run: bool = False,
) -> dict[str, object]:
    failed_required = [] if dry_run else [
        item["key"]
        for item in results
        if item.get("required") and item.get("returncode") != 0
    ]
    return {
        "status": "pass" if not failed_required else "fail",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "repo_root": str(REPO_ROOT),
        "db_path": str(db_path.expanduser().resolve()),
        "writes_database": False,
        "dry_run": dry_run,
        "failed_required": failed_required,
        "results": results,
    }


def render_markdown(report: dict[str, object]) -> str:
    lines = [
        "# Projectized Delivery Verification",
        "",
        f"- Status: **{report['status']}**",
        f"- Generated at: `{report['generated_at']}`",
        f"- Repository: `{report['repo_root']}`",
        f"- Database: `{report['db_path']}`",
        f"- Writes database: `{report['writes_database']}`",
        f"- Dry run: `{report['dry_run']}`",
        "",
        "## Results",
        "",
        "| Check | Status | Return Code | Description |",
        "|---|---|---:|---|",
    ]
    for item in report.get("results") or []:
        lines.append(
            f"| {item['key']} | {item['status']} | {item['returncode']} | {item['description']} |"
        )
    failed = report.get("failed_required") or []
    lines.extend(["", "## Failed Required Checks", ""])
    if failed:
        for item in failed:
            lines.append(f"- {item}")
    else:
        lines.append("- None")
    lines.extend([
        "",
        "## Safety Notes",
        "",
        "- This verifier runs local checks only.",
        "- The delivery gate remains read-only and does not read secrets or business table rows.",
        "- The real-sample apply tool must still require an explicit user-confirmed flag before writing accounts, folders, grants, or manual project memory.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local projectized delivery verification checks.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--include-frontend", action="store_true", help="Also run npm --prefix frontend run build.")
    parser.add_argument("--include-health", action="store_true", help="Also check the local health endpoint.")
    parser.add_argument("--include-ui", action="store_true", help="Also verify UI-facing permission payloads against the running app.")
    parser.add_argument("--health-url", default="http://127.0.0.1:9590/api/health")
    parser.add_argument("--app-base-url", default="http://127.0.0.1:9590")
    parser.add_argument("--fail-on-blocked", action="store_true", help="Require the delivery gate to be ready.")
    parser.add_argument("--dry-run", action="store_true", help="Show the command plan without running checks.")
    args = parser.parse_args()

    commands = build_command_plan(
        db_path=args.db,
        include_frontend=args.include_frontend,
        include_health=args.include_health,
        include_ui=args.include_ui,
        health_url=args.health_url,
        app_base_url=args.app_base_url,
        fail_on_blocked=args.fail_on_blocked,
    )
    if args.dry_run:
        results = [
            {
                **asdict(command),
                "returncode": None,
                "status": "planned",
                "stdout_tail": "",
                "stderr_tail": "",
            }
            for command in commands
        ]
    else:
        results = run_commands(commands)

    report = build_report(results, db_path=args.db, dry_run=args.dry_run)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
