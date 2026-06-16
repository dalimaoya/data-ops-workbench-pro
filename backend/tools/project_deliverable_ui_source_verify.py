"""Source-level checks for projectized UI permission affordances.

This verifier is intentionally narrow. It checks the front-end contracts that
make high-risk projectized actions visible-but-disabled or route-guarded before
the user can trigger a backend request.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
FORM_FILL_PAGE = REPO_ROOT / "frontend" / "src" / "pages" / "form-fill" / "FormFillPage.tsx"
APP_PAGE = REPO_ROOT / "frontend" / "src" / "App.tsx"


@dataclass(frozen=True)
class SourceCheck:
    key: str
    status: str
    detail: str
    evidence: dict[str, Any]


def _contains_all(source: str, snippets: list[str]) -> bool:
    return all(snippet in source for snippet in snippets)


def _count(source: str, snippet: str) -> int:
    return source.count(snippet)


def _check(key: str, passed: bool, detail: str, evidence: dict[str, Any]) -> SourceCheck:
    return SourceCheck(key=key, status="pass" if passed else "fail", detail=detail, evidence=evidence)


def _as_dict(item: SourceCheck) -> dict[str, Any]:
    return {
        "key": item.key,
        "status": item.status,
        "detail": item.detail,
        "evidence": item.evidence,
    }


def verify_source_texts(form_fill_source: str, app_source: str) -> list[SourceCheck]:
    checks: list[SourceCheck] = []

    create_submission_contract = [
        "const canCreateSubmissionForTask =",
        "task.status === 'running'",
        "(taskHasAction(task, 'fill') || taskHasAction(task, 'submit'))",
    ]
    checks.append(_check(
        "form_fill_create_submission_contract",
        _contains_all(form_fill_source, create_submission_contract),
        "new submission candidates must require a running task and fill or submit action.",
        {"required_snippets": create_submission_contract},
    ))

    checks.append(_check(
        "form_fill_running_task_options_filter",
        ".filter(canCreateSubmissionForTask)" in form_fill_source,
        "running task options must be filtered by the create-submission permission contract.",
        {"required_snippet": ".filter(canCreateSubmissionForTask)"},
    ))

    checks.append(_check(
        "form_fill_manage_form_buttons_disabled",
        _contains_all(form_fill_source, [
            "disabled={!hasProjectAction('manage_form')}>{t('formFill.newForm')}</Button>",
            "disabled={!hasProjectAction('manage_form') || forms.length === 0}>{t('formFill.newTask')}</Button>",
        ]),
        "form and task creation buttons must be disabled without manage_form.",
        {
            "required_snippets": [
                "disabled={!hasProjectAction('manage_form')}>{t('formFill.newForm')}</Button>",
                "disabled={!hasProjectAction('manage_form') || forms.length === 0}>{t('formFill.newTask')}</Button>",
            ]
        },
    ))

    submit_button_count = _count(form_fill_source, "disabled={runningTaskOptions.length === 0}")
    checks.append(_check(
        "form_fill_submit_buttons_disabled",
        submit_button_count >= 2,
        "top-level and todo-panel new-submission buttons must be disabled without permitted running tasks.",
        {
            "required_snippet": "disabled={runningTaskOptions.length === 0}",
            "actual_count": submit_button_count,
            "minimum_count": 2,
        },
    ))

    submit_switch_contract = [
        "disabled={submissionMode === 'edit'",
        "? !editingSubmission || !canSubmitSubmissionRecord(editingSubmission)",
        ": !canSubmitForTask(submissionTask)}",
    ]
    checks.append(_check(
        "form_fill_submit_switch_disabled",
        _contains_all(form_fill_source, submit_switch_contract),
        "submission modal submit switch must be disabled unless the task or submission has submit permission.",
        {"required_snippets": submit_switch_contract},
    ))

    checks.append(_check(
        "form_fill_empty_scope_feedback",
        _contains_all(form_fill_source, [
            "formScopeActions.length === 0",
            "formFill.noScopePermissionTitle",
            "getFormFillEmptyText",
        ]),
        "form fill page must keep explicit empty-scope feedback for accounts without folder actions.",
        {"required_snippets": ["formScopeActions.length === 0", "formFill.noScopePermissionTitle", "getFormFillEmptyText"]},
    ))

    route_contracts = [
        # v6: form fill is gated by folder action (RequireAction), not a hard role guard,
        # so granted operators reach it and ungranted accounts do not.
        '<Route path="/form-fill" element={<RequireAction actions={[\'fill\', \'submit\', \'manage_form\']}><FormFillPage /></RequireAction>} />',
        '<Route path="/table-config" element={<RequireRole roles={[\'admin\']}><TableConfigList /></RequireRole>} />',
        '<Route path="/project-permissions" element={<RequireRole roles={[\'admin\']}><ProjectPermissionsPage /></RequireRole>} />',
        '<Route path="/plugin-center" element={<RequireRole roles={[\'superadmin\']}><PluginCenterPage /></RequireRole>} />',
    ]
    checks.append(_check(
        "app_projectized_route_guards",
        _contains_all(app_source, route_contracts),
        "form fill must keep its folder-action guard; admin-only projectized routes must keep their role guards.",
        {"required_snippets": route_contracts},
    ))

    return checks


def build_report(*, form_fill_path: Path = FORM_FILL_PAGE, app_path: Path = APP_PAGE) -> dict[str, Any]:
    form_fill_source = form_fill_path.read_text(encoding="utf-8")
    app_source = app_path.read_text(encoding="utf-8")
    items = verify_source_texts(form_fill_source, app_source)
    failed = [item.key for item in items if item.status != "pass"]
    return {
        "status": "pass" if not failed else "fail",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "writes_database": False,
        "writes_frontend_state": False,
        "failed": failed,
        "items": [_as_dict(item) for item in items],
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Projectized UI Source Verification",
        "",
        f"- Status: **{report['status']}**",
        f"- Generated at: `{report['generated_at']}`",
        f"- Writes database: `{report['writes_database']}`",
        f"- Writes frontend state: `{report['writes_frontend_state']}`",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for item in report["items"]:
        lines.append(f"| `{item['key']}` | {item['status']} | {item['detail']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify projectized UI permission source contracts.")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = parser.parse_args(argv)

    report = build_report()
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
