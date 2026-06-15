"""Read-only delivery gate for projectized acceptance.

The gate composes the readiness report and real-sample plan into one status
that is easier to use in automation. It never creates accounts, folders,
permissions, project memory, backups, or business data.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from tools.project_deliverable_readiness import DEFAULT_DB_PATH, analyze_database, build_sample_plan
except ModuleNotFoundError:  # pragma: no cover - direct script execution path
    from project_deliverable_readiness import DEFAULT_DB_PATH, analyze_database, build_sample_plan


def _status_item(key: str, status: str, detail: str, blocking: bool = False) -> dict[str, Any]:
    return {
        "key": key,
        "status": status,
        "detail": detail,
        "blocking": blocking,
    }


def build_delivery_gate(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    report = analyze_database(db_path)
    plan = build_sample_plan(report)
    preflight = plan.get("preflight") or {}
    confirmation_package = plan.get("confirmation_package") or {}

    preflight_status = preflight.get("status", "unknown")
    requires_confirmation = bool(confirmation_package.get("requires_user_confirmation"))
    if report.get("delivery_ready") and preflight_status == "clear":
        gate_status = "ready"
        next_action = "真实样本已满足项目化交付验收条件，可继续执行非破坏性演示验收。"
    elif preflight_status == "conflict":
        gate_status = "conflict"
        next_action = "先处理预案命名或动作冲突，再决定复用、改名、跳过或继续创建真实样本。"
    elif requires_confirmation:
        gate_status = "blocked_until_user_confirmation"
        next_action = "等待用户确认后，才能创建测试账号、业务目录、文件夹授权和 manual 项目记忆。"
    else:
        gate_status = "not_ready"
        next_action = "继续只读盘点、自动化验收或文档收口，暂不写真实库。"

    status_items = [
        _status_item(
            "readiness",
            "pass" if report.get("delivery_ready") else "gap",
            "真实样本已 READY。" if report.get("delivery_ready") else (
                "真实样本仍缺：" + ", ".join(report.get("confirm_required_gaps") or [])
            ),
            blocking=not report.get("delivery_ready"),
        ),
        _status_item(
            "plan_preflight",
            "pass" if preflight_status == "clear" else "conflict",
            "预案冲突预检通过。" if preflight_status == "clear" else "预案存在命名或动作集合冲突。",
            blocking=preflight_status == "conflict",
        ),
        _status_item(
            "confirmation",
            "blocked" if requires_confirmation else "pass",
            confirmation_package.get("summary") or "No confirmation package summary.",
            blocking=requires_confirmation,
        ),
        _status_item(
            "real_writes",
            "blocked" if requires_confirmation else "not_required",
            "确认前禁止创建账号、目录、授权、项目记忆或执行真实回写/恢复/DDL。",
            blocking=requires_confirmation,
        ),
    ]

    return {
        "gate_status": gate_status,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_path": report.get("db_path"),
        "writes_database": False,
        "next_action": next_action,
        "status_items": status_items,
        "readiness": {
            "delivery_ready": report.get("delivery_ready"),
            "confirm_required_gaps": report.get("confirm_required_gaps") or [],
            "counts": report.get("counts") or {},
        },
        "plan": {
            "plan_status": plan.get("plan_status"),
            "preflight_status": preflight_status,
            "confirmation_status": confirmation_package.get("status"),
            "requires_user_confirmation": requires_confirmation,
            "writes_database": plan.get("writes_database") is True,
        },
    }


def render_gate_markdown(gate: dict[str, Any]) -> str:
    lines = [
        "# Projectized Delivery Gate",
        "",
        f"- Gate status: **{gate['gate_status']}**",
        f"- Database: `{gate['db_path']}`",
        f"- Generated at: `{gate['generated_at']}`",
        f"- Writes database: `{gate['writes_database']}`",
        "",
        "## Next Action",
        "",
        gate["next_action"],
        "",
        "## Gate Items",
        "",
        "| Gate | Status | Blocking | Detail |",
        "|---|---|---|---|",
    ]
    for item in gate.get("status_items") or []:
        lines.append(f"| {item['key']} | {item['status']} | {item['blocking']} | {item['detail']} |")

    lines.extend([
        "",
        "## Readiness Summary",
        "",
        "```json",
        json.dumps(gate.get("readiness") or {}, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Plan Summary",
        "",
        "```json",
        json.dumps(gate.get("plan") or {}, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Safety Notes",
        "",
        "- This gate is read-only.",
        "- It does not read password hashes, datasource passwords, AI keys, webhook secrets, or business table rows.",
        "- A `blocked_until_user_confirmation` status is expected while real sample creation has not been approved.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only projectized delivery gate.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to platform.db")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--fail-on-blocked", action="store_true", help="Exit 1 unless the gate status is ready.")
    parser.add_argument("--fail-on-conflict", action="store_true", help="Exit 1 only when the gate status is conflict.")
    args = parser.parse_args()

    gate = build_delivery_gate(args.db)
    if args.format == "json":
        print(json.dumps(gate, ensure_ascii=False, indent=2))
    else:
        print(render_gate_markdown(gate), end="")

    if args.fail_on_conflict and gate["gate_status"] == "conflict":
        return 1
    if args.fail_on_blocked and gate["gate_status"] != "ready":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
