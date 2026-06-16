"""Coverage for source-level UI permission contract verification."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.project_deliverable_ui_source_verify import (
    APP_PAGE,
    FORM_FILL_PAGE,
    build_report,
    verify_source_texts,
)


def _failed_keys(items):
    return [item.key for item in items if item.status != "pass"]


def test_current_ui_permission_source_contracts_pass():
    report = build_report()
    assert report["status"] == "pass"
    assert report["writes_database"] is False
    assert report["writes_frontend_state"] is False


def test_missing_manage_form_disabled_contract_fails():
    form_source = FORM_FILL_PAGE.read_text(encoding="utf-8").replace(
        "disabled={!hasProjectAction('manage_form')}>{t('formFill.newForm')}</Button>",
        "disabled={false}>{t('formFill.newForm')}</Button>",
    )
    items = verify_source_texts(form_source, APP_PAGE.read_text(encoding="utf-8"))
    assert "form_fill_manage_form_buttons_disabled" in _failed_keys(items)


def test_missing_submit_task_filter_fails():
    form_source = FORM_FILL_PAGE.read_text(encoding="utf-8").replace(
        ".filter(canCreateSubmissionForTask)",
        ".filter(item => item.status === 'running')",
    )
    items = verify_source_texts(form_source, APP_PAGE.read_text(encoding="utf-8"))
    assert "form_fill_running_task_options_filter" in _failed_keys(items)


def test_missing_project_permission_route_guard_fails():
    app_source = APP_PAGE.read_text(encoding="utf-8").replace(
        '<Route path="/project-permissions" element={<RequireRole roles={[\'admin\']}><ProjectPermissionsPage /></RequireRole>} />',
        '<Route path="/project-permissions" element={<ProjectPermissionsPage />} />',
    )
    items = verify_source_texts(FORM_FILL_PAGE.read_text(encoding="utf-8"), app_source)
    assert "app_projectized_route_guards" in _failed_keys(items)


if __name__ == "__main__":
    test_current_ui_permission_source_contracts_pass()
    test_missing_manage_form_disabled_contract_fails()
    test_missing_submit_task_filter_fails()
    test_missing_project_permission_route_guard_fails()
