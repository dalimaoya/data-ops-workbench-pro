"""Local verifier command planning coverage."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.project_deliverable_verify import build_command_plan, build_report


def _run_verify_cli(*args: str) -> subprocess.CompletedProcess[str]:
    tool_path = Path(__file__).resolve().parents[1] / "tools" / "project_deliverable_verify.py"
    return subprocess.run(
        [sys.executable, str(tool_path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_verify_command_plan_defaults_to_backend_read_only_checks():
    commands = build_command_plan()
    keys = [item.key for item in commands]
    assert keys == [
        "delivery_gate",
        "gate_tests",
        "readiness_tests",
        "acceptance_tests",
        "apply_sample_tests",
        "role_verify_tests",
        "ui_payload_tests",
        "ui_source_tests",
        "ui_source_verify",
        "real_role_boundary",
        "folder_permission_tests",
        "project_memory_tests",
        "data_maintenance_permission_tests",
        "data_scene_permission_tests",
        "log_center_permission_tests",
        "ai_memory_tests",
        "smart_import_memory_tests",
        "batch_onboarding_project_tests",
        "dashboard_project_scope_tests",
        "core_project_audit_tests",
        "form_fill_tests",
        "compileall",
        "diff_check",
    ]
    gate = commands[0]
    assert "--fail-on-conflict" in gate.argv
    assert "--fail-on-blocked" not in gate.argv
    assert "frontend_build" not in keys
    assert "health_check" not in keys
    assert "ui_payload_verify" not in keys


def test_verify_command_plan_exposes_optional_checks_and_final_gate():
    commands = build_command_plan(include_frontend=True, include_health=True, include_ui=True, fail_on_blocked=True)
    keys = [item.key for item in commands]
    assert "frontend_build" in keys
    assert "health_check" in keys
    assert "ui_payload_verify" in keys
    gate = commands[0]
    assert "--fail-on-blocked" in gate.argv
    assert "--fail-on-conflict" not in gate.argv


def test_verify_dry_run_json_outputs_command_plan_without_failures():
    result = _run_verify_cli("--dry-run", "--format", "json")
    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report["status"] == "pass"
    assert report["dry_run"] is True
    assert report["writes_database"] is False
    assert report["failed_required"] == []
    assert all(item["status"] == "planned" for item in report["results"])


def test_build_report_marks_failed_required_command():
    report = build_report([
        {
            "key": "demo",
            "description": "demo",
            "argv": ["false"],
            "required": True,
            "returncode": 1,
            "status": "fail",
            "stdout_tail": "",
            "stderr_tail": "",
        }
    ])
    assert report["status"] == "fail"
    assert report["failed_required"] == ["demo"]


if __name__ == "__main__":
    test_verify_command_plan_defaults_to_backend_read_only_checks()
    test_verify_command_plan_exposes_optional_checks_and_final_gate()
    test_verify_dry_run_json_outputs_command_plan_without_failures()
    test_build_report_marks_failed_required_command()
