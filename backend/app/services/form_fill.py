"""Project-scoped form fill service.

Manages forms, tasks, submissions, review state, schema validation, preflight,
backup preparation, and guarded writeback execution.
"""

from __future__ import annotations

import json
import calendar
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models import (
    DataReviewRecord,
    DatasourceConfig,
    FieldConfig,
    FormApprovalRecord,
    FormFillTask,
    FormSubmission,
    FormTaskAssignee,
    FormTaskPeriod,
    FormTaskReminderLog,
    Notification,
    ProjectFolder,
    ProjectForm,
    ProjectResourceBinding,
    TableConfig,
    UserAccount,
    _now_bjt,
)
from app.services.project_context import ensure_project_root_folder, resolve_project_id
from app.services.project_permissions import (
    has_folder_permission,
    has_resource_permission,
    is_admin_scope,
    list_permitted_folder_ids,
    resolve_resource_actions,
)
from app.services.db_ops import exec_sql, placeholder, qualified_table, quote_col
from app.services.table_backup import (
    cleanup_unrecorded_table_backup,
    create_table_backup,
    generate_batch_no,
)
from app.services.writeback_recording import record_writeback_activity
from app.utils.crypto import decrypt_password
from app.utils.notifications import create_notification
from app.utils.remote_db import _connect


class FormFillError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


VISIBLE_FORM_ACTIONS = {"view", "fill", "submit", "approve", "writeback", "manage_form"}
VISIBLE_TASK_ACTIONS = {"view", "fill", "submit", "approve", "writeback", "manage_form"}
VALID_FORM_STATUS = {"draft", "enabled", "archived"}
VALID_TASK_STATUS = {"draft", "running", "closed"}
VALID_SUBMISSION_STATUS = {"draft", "submitted", "returned", "approved", "written_back"}
FORM_FILL_COMPLETED_STATUSES = {"submitted", "approved", "written_back"}
# P3: submit_mode drives the submit flow. review_writeback = legacy (default).
VALID_SUBMIT_MODE = {"review_writeback", "direct", "draft_only"}
DEFAULT_SUBMIT_MODE = "review_writeback"


def _resolve_submit_mode(db: Session, *, form_id: int) -> str:
    """The form's submit_mode, normalized; unknown/dirty values fall back to review_writeback."""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    mode = (form.submit_mode or DEFAULT_SUBMIT_MODE).strip().lower()
    return mode if mode in VALID_SUBMIT_MODE else DEFAULT_SUBMIT_MODE


def update_form_submit_mode(db: Session, *, user: UserAccount, form_id: int, submit_mode: str) -> ProjectForm:
    """Change a form's submit_mode (manage_form gated). In-progress drafts use the new mode next submit."""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    _ensure_folder_action(db, user, form.project_id, form.folder_id, "manage_form")
    mode = (submit_mode or "").strip().lower()
    if mode not in VALID_SUBMIT_MODE:
        raise FormFillError("submit_mode 不合法")
    form.submit_mode = mode
    form.updated_by = _username(user)
    form.updated_at = _now_bjt()
    db.flush()
    return form


def create_project_form(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    folder_id: Optional[int],
    table_config_id: int,
    form_name: str,
    form_type: str = "single_table",
    form_schema: Optional[dict[str, Any]] = None,
    submit_mode: str = "review_writeback",
    status: str = "draft",
    remark: Optional[str] = None,
) -> ProjectForm:
    resolved_project_id = resolve_project_id(db, project_id)
    table_config = _get_table_config(db, table_config_id, resolved_project_id)
    resolved_folder_id = _resolve_form_folder_id(db, resolved_project_id, folder_id, table_config_id)
    _ensure_folder_action(db, user, resolved_project_id, resolved_folder_id, "manage_form")
    if not has_resource_permission(
        db,
        user=user,
        project_id=resolved_project_id,
        resource_type="table_config",
        resource_id=table_config.id,
        action="view",
    ):
        raise FormFillError("无权基于该纳管表生成填报表单", 403)
    if status not in VALID_FORM_STATUS:
        raise FormFillError("表单状态不合法")
    normalized_submit_mode = (submit_mode or DEFAULT_SUBMIT_MODE).strip().lower()
    if normalized_submit_mode not in VALID_SUBMIT_MODE:
        raise FormFillError("submit_mode 不合法")

    schema = form_schema or build_form_schema_from_table(db, table_config.id)
    row = ProjectForm(
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        table_config_id=table_config.id,
        form_code=_generate_code("FORM"),
        form_name=form_name.strip(),
        form_type=form_type or "single_table",
        form_schema_json=_json_dumps(schema),
        submit_mode=normalized_submit_mode,
        status=status,
        remark=remark,
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(row)
    db.flush()
    _upsert_resource_binding(
        db,
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        resource_type="form",
        resource_id=row.id,
        display_name=row.form_name,
        operator=_username(user),
    )
    return row


def list_project_forms(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    folder_id: Optional[int] = None,
    keyword: Optional[str] = None,
    status: Optional[str] = None,
) -> dict[str, Any]:
    resolved_project_id = resolve_project_id(db, project_id)
    query = db.query(ProjectForm).filter(
        ProjectForm.project_id == resolved_project_id,
        ProjectForm.is_deleted == 0,
    )
    if folder_id is not None:
        query = query.filter(ProjectForm.folder_id == folder_id)
    if status:
        query = query.filter(ProjectForm.status == status)
    if keyword:
        query = query.filter(or_(
            ProjectForm.form_name.contains(keyword),
            ProjectForm.form_code.contains(keyword),
        ))
    rows = query.order_by(ProjectForm.id.desc()).all()
    visible = [row for row in rows if _can_see_form(db, user, row)]
    return {"total": len(visible), "items": [form_to_item(db, row, user=user, include_schema=False) for row in visible]}


def get_project_form(db: Session, *, user: UserAccount, form_id: int) -> ProjectForm:
    row = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if row is None:
        raise FormFillError("填报表单不存在", 404)
    if not (_can_see_form(db, user, row) or _can_see_form_via_assigned_task(db, user, row)):
        raise FormFillError("无权查看该填报表单", 403)
    return row


def create_form_task(
    db: Session,
    *,
    user: UserAccount,
    form_id: int,
    task_name: str,
    target_folder_ids: Iterable[int],
    cycle_type: str = "once",
    due_at: Optional[datetime] = None,
    status: str = "draft",
    submit_policy: str = "per_folder",
    remark: Optional[str] = None,
) -> FormFillTask:
    form = get_project_form(db, user=user, form_id=form_id)
    _ensure_form_action(db, user, form, "manage_form")
    if status not in VALID_TASK_STATUS:
        raise FormFillError("填报任务状态不合法")

    target_ids = _normalize_folder_ids(list(target_folder_ids))
    if not target_ids:
        if form.folder_id is None:
            raise FormFillError("填报任务至少需要一个目标文件夹")
        target_ids = [form.folder_id]
    for folder_id in target_ids:
        _ensure_folder_exists(db, form.project_id, folder_id)
        _ensure_folder_action(db, user, form.project_id, folder_id, "manage_form")

    row = FormFillTask(
        project_id=form.project_id,
        form_id=form.id,
        task_code=_generate_code("FFT"),
        task_name=task_name.strip(),
        target_folder_ids_json=_json_dumps(target_ids),
        cycle_type=cycle_type or "once",
        due_at=due_at,
        status=status,
        submit_policy=submit_policy or "per_folder",
        remark=remark,
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(row)
    db.flush()
    _upsert_resource_binding(
        db,
        project_id=form.project_id,
        folder_id=form.folder_id,
        resource_type="form_task",
        resource_id=row.id,
        display_name=row.task_name,
        operator=_username(user),
    )
    return row


def list_form_tasks(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    folder_id: Optional[int] = None,
    status: Optional[str] = None,
) -> dict[str, Any]:
    resolved_project_id = resolve_project_id(db, project_id)
    query = db.query(FormFillTask).filter(
        FormFillTask.project_id == resolved_project_id,
        FormFillTask.is_deleted == 0,
    )
    if status:
        query = query.filter(FormFillTask.status == status)
    rows = query.order_by(FormFillTask.id.desc()).all()
    visible = []
    for row in rows:
        if folder_id is not None and folder_id not in _task_target_folder_ids(row):
            continue
        if _can_see_task(db, user, row):
            visible.append(row)
    return {"total": len(visible), "items": [task_to_item(db, row, user=user) for row in visible]}


def scan_form_fill_task_reminders(
    db: Session,
    *,
    due_within_hours: int = 24,
    include_overdue: bool = True,
    suppress_within_hours: int = 12,
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    trigger: str = "scheduler",
    task_id: Optional[int] = None,
) -> dict[str, Any]:
    """Scan running fill tasks and notify responsible users for due items.

    This is intentionally a reminder pass only: it does not create submissions,
    close tasks, approve data, or write business tables.
    """
    window_hours = max(1, min(int(due_within_hours or 24), 720))
    # keep an explicit 0 (manual remind = no time-suppression); only None falls back to 12
    suppress_hours = max(0, min(int(12 if suppress_within_hours is None else suppress_within_hours), 720))
    now = _now_bjt()
    window_end = now + timedelta(hours=window_hours)
    suppress_since = now - timedelta(hours=suppress_hours) if suppress_hours > 0 else None
    query = db.query(FormFillTask).filter(
        FormFillTask.status == "running",
        FormFillTask.is_deleted == 0,
        FormFillTask.due_at.isnot(None),
    )
    if project_id is not None:
        query = query.filter(FormFillTask.project_id == project_id)
    if task_id is not None:
        query = query.filter(FormFillTask.id == task_id)

    rows = query.order_by(FormFillTask.due_at.asc(), FormFillTask.id.asc()).all()
    scanned_tasks = 0
    matched_tasks = 0
    pending_folders = 0
    notifications_created = 0
    notifications_suppressed = 0
    reminder_logs = 0
    overdue_tasks = 0
    due_soon_tasks = 0
    items: list[dict[str, Any]] = []

    for task in rows:
        period = _task_current_period(task, now=now)
        due_at = period["due_at"]
        if due_at is None:
            continue
        if due_at < now:
            if not include_overdue:
                continue
            reminder_type = "overdue"
            overdue_tasks += 1
        elif due_at <= window_end:
            reminder_type = "due_soon"
            due_soon_tasks += 1
        else:
            continue

        target_ids = _task_target_folder_ids(task)
        if folder_id is not None:
            if folder_id not in target_ids:
                continue
            target_ids = [folder_id]
        scanned_tasks += 1
        incomplete_folder_ids = _incomplete_task_folder_ids(
            db,
            task,
            target_ids,
            period_start=period["period_start"],
            period_end=period["period_end"],
        )
        if not incomplete_folder_ids:
            continue

        matched_tasks += 1
        pending_folders += len(incomplete_folder_ids)
        recipients = _form_fill_reminder_recipients(db, task.project_id, incomplete_folder_ids)
        title = "填报任务已逾期" if reminder_type == "overdue" else "填报任务即将截止"
        full_title = f"{title}：{task.task_name}"
        message = _build_form_fill_reminder_message(
            db,
            task,
            due_at,
            incomplete_folder_ids,
            reminder_type,
            period_label=period["period_label"],
        )
        item_notification_count = 0
        item_suppressed_count = 0
        related_url = _form_fill_task_related_url(task)
        reminder_period_id = _resolve_period_id_for_now(db, task, period["period_start"])
        for user in recipients:
            if suppress_since is not None and _has_recent_form_fill_reminder(
                db,
                user_id=user.id,
                title=full_title,
                message=message,
                since=suppress_since,
            ):
                notifications_suppressed += 1
                item_suppressed_count += 1
                _log_reminder(db, task=task, period_id=reminder_period_id, reminder_type=reminder_type,
                              sent_to=user.id, result="suppressed", notification_id=None, trigger=trigger)
                reminder_logs += 1
                continue
            notif = create_notification(
                db,
                user.id,
                full_title,
                message,
                "warning",
                related_url,
            )
            db.flush()
            notifications_created += 1
            item_notification_count += 1
            _log_reminder(db, task=task, period_id=reminder_period_id, reminder_type=reminder_type,
                          sent_to=user.id, result="sent", notification_id=notif.id, trigger=trigger)
            reminder_logs += 1
        items.append({
            "task_id": task.id,
            "task_name": task.task_name,
            "reminder_type": reminder_type,
            "period_key": period["period_key"],
            "period_label": period["period_label"],
            "due_at": due_at.isoformat(),
            "pending_folder_count": len(incomplete_folder_ids),
            "recipient_count": len(recipients),
            "notification_count": item_notification_count,
            "suppressed_count": item_suppressed_count,
        })

    db.flush()  # ensure notifications + reminder-log rows are visible before the caller commits
    return {
        "scanned_task_count": scanned_tasks,
        "matched_task_count": matched_tasks,
        "pending_folder_count": pending_folders,
        "notification_count": notifications_created,
        "suppressed_notification_count": notifications_suppressed,
        "reminder_log_count": reminder_logs,
        "overdue_task_count": overdue_tasks,
        "due_soon_task_count": due_soon_tasks,
        "items": items,
        "summary": (
            f"Form fill reminders: {matched_tasks} tasks, {pending_folders} folders, "
            f"{notifications_created} notifications, {notifications_suppressed} suppressed "
            f"(overdue {overdue_tasks}, due_soon {due_soon_tasks})"
        ),
    }


def _resolve_period_id_for_now(db: Session, task: FormFillTask, period_start: Optional[datetime]) -> Optional[int]:
    """Persisted period id for the task's current window, or None (legacy / not yet opened)."""
    code = _period_code(_normalize_cycle(task.cycle_type), period_start)
    row = db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id,
        FormTaskPeriod.period_code == code,
        FormTaskPeriod.is_deleted == 0,
    ).first()
    return row.id if row else None


def _log_reminder(
    db: Session, *, task: FormFillTask, period_id: Optional[int], reminder_type: str,
    sent_to: int, result: str, notification_id: Optional[int], trigger: str,
) -> None:
    """Audit row for one reminder dispatch, dual-written alongside the Notification."""
    db.add(FormTaskReminderLog(
        project_id=task.project_id, task_id=task.id, period_id=period_id, assignee_id=None,
        reminder_type=reminder_type, channel="in_app", sent_to=sent_to,
        result=result, notification_id=notification_id, trigger=trigger,
    ))


def remind_task(db: Session, *, user: UserAccount, task_id: int, folder_id: Optional[int] = None) -> dict[str, Any]:
    """Manual catch-up reminder: gate manage_form per target folder, then scan this task only
    with no time-based suppression (a deliberate nudge to incomplete recipients)."""
    task = get_form_task(db, user=user, task_id=task_id)
    for fid in _task_target_folder_ids(task):
        _ensure_folder_action(db, user, task.project_id, fid, "manage_form")
    return scan_form_fill_task_reminders(
        db, task_id=task.id, project_id=task.project_id, folder_id=folder_id,
        trigger="manual", suppress_within_hours=0,
    )


def get_form_task(db: Session, *, user: UserAccount, task_id: int) -> FormFillTask:
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError("填报任务不存在", 404)
    if not _can_see_task(db, user, row):
        raise FormFillError("无权查看该填报任务", 403)
    return row


def update_form_task_status(
    db: Session,
    *,
    user: UserAccount,
    task_id: int,
    status: str,
) -> FormFillTask:
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError("填报任务不存在", 404)
    next_status = (status or "").strip().lower()
    if next_status not in {"running", "closed"}:
        raise FormFillError("填报任务状态只允许切换为 running 或 closed")
    for folder_id in _task_target_folder_ids(row):
        _ensure_folder_action(db, user, row.project_id, folder_id, "manage_form")
    if row.status == next_status:
        return row
    row.status = next_status
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    # P2: persisted periods are opt-in via auto_period; legacy tasks (auto_period=0) are untouched.
    if next_status == "running" and row.auto_period == 1:
        open_period(db, row, operator=_username(user))
    elif next_status == "closed":
        _close_open_periods(db, row, operator=_username(user))
    db.flush()
    return row


def create_form_submission(
    db: Session,
    *,
    user: UserAccount,
    task_id: int,
    folder_id: int,
    data: dict[str, Any],
    submit: bool = False,
    validation_result: Optional[dict[str, Any]] = None,
) -> FormSubmission:
    task = get_form_task(db, user=user, task_id=task_id)
    _ensure_task_accepts_fill(task, "新增提交")
    submit_mode_value = _resolve_submit_mode(db, form_id=task.form_id)
    if submit and submit_mode_value == "draft_only":
        raise FormFillError("该表单为暂存模式，不能直接提交")
    target_ids = _task_target_folder_ids(task)
    if folder_id not in target_ids:
        raise FormFillError("该文件夹不在填报任务范围内", 403)
    action = "submit" if submit else "fill"
    _ensure_folder_action(db, user, task.project_id, folder_id, action)
    prepared_data, prepared_validation, prepared_diff = _prepare_submission_payload(
        db,
        form_id=task.form_id,
        data=data,
        validation_result=validation_result,
        block_invalid=submit,
    )
    row = FormSubmission(
        project_id=task.project_id,
        task_id=task.id,
        form_id=task.form_id,
        folder_id=folder_id,
        submission_code=_generate_code("SUB"),
        submitter_user=_username(user),
        status="submitted" if submit else "draft",
        data_json=_json_dumps(prepared_data),
        diff_json=_json_dumps(prepared_diff),
        validation_result_json=_json_dumps(prepared_validation),
        submitted_at=_now_bjt() if submit else None,
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(row)
    db.flush()
    if submit:
        _sync_assignee_on_submission(db, task, row, new_status="submitted")
        _apply_submit_mode_post_actions(db, user=user, task=task, row=row, mode=submit_mode_value)
    return row


def list_form_submissions(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    task_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    status: Optional[str] = None,
    statuses: Optional[Iterable[str]] = None,
    submitter_user: Optional[str] = None,
    mine: bool = False,
    period_scope: Optional[str] = None,
    period_key: Optional[str] = None,
) -> dict[str, Any]:
    resolved_project_id = resolve_project_id(db, project_id)
    normalized_period_scope = _normalize_period_scope(period_scope)
    normalized_period_key = (period_key or "").strip()
    query = db.query(FormSubmission).filter(
        FormSubmission.project_id == resolved_project_id,
        FormSubmission.is_deleted == 0,
    )
    if task_id is not None:
        query = query.filter(FormSubmission.task_id == task_id)
    if folder_id is not None:
        query = query.filter(FormSubmission.folder_id == folder_id)
    if status:
        query = query.filter(FormSubmission.status == status)
    normalized_statuses = _normalize_submission_statuses(statuses)
    if normalized_statuses:
        query = query.filter(FormSubmission.status.in_(normalized_statuses))
    if submitter_user:
        submitter_keyword = submitter_user.strip()
        if submitter_keyword:
            query = query.filter(FormSubmission.submitter_user.contains(submitter_keyword))
    if mine:
        query = query.filter(FormSubmission.submitter_user == _username(user))
    rows = query.order_by(FormSubmission.id.desc()).all()
    visible = [row for row in rows if _can_see_submission(db, user, row)]
    items = [submission_to_item(row, db=db, user=user, include_data=False) for row in visible]
    period_summary = _build_submission_period_summary(items)
    filtered_items = _filter_submission_items_by_period(
        items,
        period_scope=normalized_period_scope,
        period_key=normalized_period_key,
    )
    return {"total": len(filtered_items), "items": filtered_items, "period_summary": period_summary}


def get_form_submission(db: Session, *, user: UserAccount, submission_id: int) -> FormSubmission:
    row = db.query(FormSubmission).filter(
        FormSubmission.id == submission_id,
        FormSubmission.is_deleted == 0,
    ).first()
    if row is None:
        raise FormFillError("填报提交不存在", 404)
    if not _can_see_submission(db, user, row):
        raise FormFillError("无权查看该填报提交", 403)
    return row


def update_form_submission(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
    data: dict[str, Any],
    validation_result: Optional[dict[str, Any]] = None,
) -> FormSubmission:
    row = _get_submission_for_owner(db, user, submission_id)
    if row.status not in {"draft", "returned"}:
        raise FormFillError("当前提交状态不允许修改")
    task = _get_task_for_submission(db, row)
    _ensure_task_accepts_fill(task, "修改提交")
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "fill")
    prepared_data, prepared_validation, prepared_diff = _prepare_submission_payload(
        db,
        form_id=row.form_id,
        data=data,
        validation_result=validation_result,
        block_invalid=False,
    )
    row.data_json = _json_dumps(prepared_data)
    row.diff_json = _json_dumps(prepared_diff)
    row.validation_result_json = _json_dumps(prepared_validation)
    row.status = "draft"
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    _withdraw_pending_approval(db, row)  # frees the unique pending slot for a future resubmit
    return row


def submit_form_submission(db: Session, *, user: UserAccount, submission_id: int) -> FormSubmission:
    row = _get_submission_for_owner(db, user, submission_id)
    if row.status not in {"draft", "returned"}:
        raise FormFillError("当前提交状态不允许提交")
    task = _get_task_for_submission(db, row)
    _ensure_task_accepts_fill(task, "提交数据")
    submit_mode_value = _resolve_submit_mode(db, form_id=row.form_id)
    if submit_mode_value == "draft_only":
        raise FormFillError("该表单为暂存模式，不能直接提交")
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "submit")
    data = _json_loads(row.data_json, {})
    prepared_data, prepared_validation, prepared_diff = _prepare_submission_payload(
        db,
        form_id=row.form_id,
        data=data,
        validation_result=None,
        block_invalid=True,
    )
    row.data_json = _json_dumps(prepared_data)
    row.diff_json = _json_dumps(prepared_diff)
    row.validation_result_json = _json_dumps(prepared_validation)
    row.status = "submitted"
    row.submitted_at = _now_bjt()
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    _sync_assignee_on_submission(db, task, row, new_status="submitted")
    _apply_submit_mode_post_actions(db, user=user, task=task, row=row, mode=submit_mode_value)
    return row


def copy_form_submission_as_draft(db: Session, *, user: UserAccount, submission_id: int) -> FormSubmission:
    source = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, source.project_id, source.folder_id, "fill")
    task = db.query(FormFillTask).filter(
        FormFillTask.id == source.task_id,
        FormFillTask.is_deleted == 0,
    ).first()
    if task is None:
        raise FormFillError("填报任务不存在", 404)
    _ensure_task_accepts_fill(task, "复制为新草稿")
    data = _json_loads(source.data_json, {})
    prepared_data, prepared_validation, prepared_diff = _prepare_submission_payload(
        db,
        form_id=source.form_id,
        data=data,
        validation_result=None,
        block_invalid=False,
    )
    row = FormSubmission(
        project_id=source.project_id,
        task_id=source.task_id,
        form_id=source.form_id,
        folder_id=source.folder_id,
        submission_code=_generate_code("SUB"),
        submitter_user=_username(user),
        status="draft",
        data_json=_json_dumps(prepared_data),
        diff_json=_json_dumps(prepared_diff),
        validation_result_json=_json_dumps(prepared_validation),
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(row)
    db.flush()
    return row


# ── P3: fill-domain approval service (decide_fill_approval) + submit_mode post-actions ──

VALID_FILL_APPROVAL_TYPE = {"fill_writeback", "fill_revise"}
VALID_FILL_APPROVAL_ACTION = {"approve", "return", "reject"}
# action -> (record_status, submission_status, assignee_status, audit_stage)
_FILL_APPROVAL_DECISION = {
    "approve": ("approved", "approved", "approved", "review_approve"),
    "return": ("returned", "returned", "in_progress", "review_return"),
    "reject": ("rejected", "returned", "in_progress", "review_return"),
}


def _pending_fill_approval(db: Session, submission: FormSubmission):
    return db.query(FormApprovalRecord).filter(
        FormApprovalRecord.approval_target == "submission",
        FormApprovalRecord.target_id == submission.id,
        FormApprovalRecord.status == "pending",
        FormApprovalRecord.is_deleted == 0,
    ).first()


def _open_fill_approval(db: Session, submission: FormSubmission, *, requested_by: str,
                        approval_type: str = "fill_writeback") -> FormApprovalRecord:
    """Idempotently open a pending fill-approval for a submission."""
    existing = _pending_fill_approval(db, submission)
    if existing is not None:
        return existing
    rec = FormApprovalRecord(
        approval_code=_generate_code("FAP"), project_id=submission.project_id,
        folder_id=submission.folder_id, task_id=submission.task_id, form_id=submission.form_id,
        approval_target="submission", target_id=submission.id, approval_type=approval_type,
        status="pending", requested_by=requested_by, created_by=requested_by, updated_by=requested_by,
    )
    db.add(rec)
    db.flush()
    return rec


def _withdraw_pending_approval(db: Session, submission: FormSubmission) -> None:
    """Soft-delete a pending approval when a submission returns to draft (frees the unique slot)."""
    rec = _pending_fill_approval(db, submission)
    if rec is not None:
        rec.is_deleted = 1
        db.flush()


def _normalize_row_decisions(row_decisions) -> Optional[dict[str, Any]]:
    if not row_decisions:
        return None
    rows = []
    for item in row_decisions:
        if not isinstance(item, dict):
            continue
        decision = str(item.get("decision") or "").strip().lower()
        if decision not in {"approve", "return", "reject"}:
            continue
        entry = {"row_key": str(item.get("row_key", "")), "decision": decision}
        if item.get("reason"):
            entry["reason"] = str(item["reason"])
        rows.append(entry)
    return {"mode": "row", "rows": rows} if rows else None


def decide_fill_approval(
    db: Session, *, user: UserAccount, submission_id: int, action: str,
    comment: Optional[str] = None, row_decisions=None,
) -> FormSubmission:
    """Decide a fill approval (approve/return/reject), updating both the record and the submission."""
    row = db.query(FormSubmission).filter(
        FormSubmission.id == submission_id, FormSubmission.is_deleted == 0).first()
    if row is None:
        raise FormFillError("填报提交不存在", 404)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "approve")
    if row.status != "submitted":
        raise FormFillError("只有已提交状态可以审核")
    if action not in VALID_FILL_APPROVAL_ACTION:
        raise FormFillError("审核动作只能是 approve / return / reject")
    rec_status, sub_status, assignee_status, audit_stage = _FILL_APPROVAL_DECISION[action]
    rec = _pending_fill_approval(db, row) or _open_fill_approval(db, row, requested_by=row.submitter_user)
    operator = _username(user)
    rec.status = rec_status
    rec.approver_user = operator
    rec.approve_time = _now_bjt()
    rec.decision_comment = comment
    rec.updated_by = operator
    if action in {"return", "reject"}:
        normalized = _normalize_row_decisions(row_decisions)
        if normalized is not None:
            rec.row_decisions_json = _json_dumps(normalized)
    row.status = sub_status
    row.reviewed_by = operator
    row.reviewed_at = _now_bjt()
    row.review_comment = comment
    row.updated_by = operator
    row.updated_at = _now_bjt()
    _sync_assignee_on_submission(db, _get_task_for_submission(db, row), row, new_status=assignee_status)
    _attach_submission_period_audit(db, row, stage=audit_stage)
    db.flush()
    return row


def _auto_approve_for_direct(db: Session, *, user: UserAccount, task: FormFillTask, row: FormSubmission) -> None:
    """direct submit_mode: auto-approve (audited) then run the standard preview/backup/execute chain."""
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")  # fail-fast before any write
    operator = _username(user)
    rec = FormApprovalRecord(
        approval_code=_generate_code("FAP"), project_id=row.project_id, folder_id=row.folder_id,
        task_id=row.task_id, form_id=row.form_id, approval_target="submission", target_id=row.id,
        approval_type="fill_writeback", status="approved", requested_by=operator, approver_user=operator,
        approve_time=_now_bjt(), decision_comment="direct 模式自动通过",
        created_by=operator, updated_by=operator,
    )
    db.add(rec)
    row.status = "approved"
    row.reviewed_by = operator
    row.reviewed_at = _now_bjt()
    row.review_comment = "direct 模式自动通过"
    row.updated_by = operator
    row.updated_at = _now_bjt()
    _sync_assignee_on_submission(db, task, row, new_status="approved")
    _attach_submission_period_audit(db, row, stage="review_approve")
    db.flush()
    generate_submission_writeback_preview(db, user=user, submission_id=row.id)
    prepare_submission_writeback_backup(db, user=user, submission_id=row.id)
    execute_submission_writeback(db, user=user, submission_id=row.id)


def _apply_submit_mode_post_actions(db: Session, *, user: UserAccount, task: FormFillTask,
                                    row: FormSubmission, mode: str) -> None:
    """After a successful submit: review_writeback opens a pending approval; direct auto-runs the
    full safety chain. draft_only is blocked earlier at the submit entry."""
    if mode == "direct":
        _auto_approve_for_direct(db, user=user, task=task, row=row)
    else:
        _open_fill_approval(db, row, requested_by=row.submitter_user, approval_type="fill_writeback")


def review_form_submission(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
    action: str,
    comment: Optional[str] = None,
) -> FormSubmission:
    # Delegates to the unified approval service so the legacy /review endpoint and the new
    # /api/form-approval endpoint share one state machine. Behavior for approve/return is unchanged.
    return decide_fill_approval(db, user=user, submission_id=submission_id, action=action, comment=comment)


def generate_submission_writeback_preview(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")
    if row.status != "approved":
        raise FormFillError("只有已审核通过的填报提交可以生成回写预演")
    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError("纳管表不存在", 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()
    data = _json_loads(row.data_json, {})
    schema = _json_loads(form.form_schema_json, {})
    _, validation, schema_preview = _prepare_submission_payload(
        db,
        form_id=form.id,
        data=data,
        validation_result=None,
        block_invalid=True,
    )
    existing_diff = _json_loads(row.diff_json, {})
    existing_writeback = existing_diff.get("writeback_preview") if isinstance(existing_diff, dict) else None
    writeback_preview = _build_writeback_preview(
        table_config=table_config,
        fields=fields,
        schema=schema,
        data=data,
        validation=validation,
    )
    if isinstance(existing_writeback, dict):
        for key in ("backup", "executed"):
            if existing_writeback.get(key):
                writeback_preview[key] = existing_writeback[key]
        if writeback_preview.get("backup"):
            writeback_preview["next_step"] = "manual_confirm_writeback"
        if writeback_preview.get("executed"):
            writeback_preview["will_write"] = True
            writeback_preview["next_step"] = "completed"
    audit = _submission_period_audit_payload(
        _get_task_for_submission(db, row),
        row,
        stage="writeback_preview",
    )
    writeback_preview["period_audit"] = audit
    diff = schema_preview
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.diff_json = _json_dumps(diff)
    row.validation_result_json = _json_dumps(validation)
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    return row


def prepare_submission_writeback_backup(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = generate_submission_writeback_preview(db, user=user, submission_id=submission_id)
    diff = _json_loads(row.diff_json, {})
    writeback_preview = diff.get("writeback_preview") if isinstance(diff, dict) else None
    if not isinstance(writeback_preview, dict):
        raise FormFillError("请先生成回写预演")
    if writeback_preview.get("backup"):
        _attach_submission_period_audit(db, row, stage="writeback_backup")
        return row
    if not writeback_preview.get("can_writeback"):
        raise FormFillError("当前回写预演未通过，不能生成回写前备份")

    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError("纳管表不存在", 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if datasource is None:
        raise FormFillError("数据源不存在或未启用", 404)

    conn = None
    backup = None
    writeback_batch_no = row.writeback_batch_no or generate_batch_no("FFWB")
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            decrypt_password(datasource.password_encrypted),
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
        )
        cur = conn.cursor()
        source_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            source_qt,
            "triggered_by_form_fill_writeback_prepare",
            _username(user),
            related_writeback_batch_no=writeback_batch_no,
            remark=f"填报提交 {row.submission_code} 回写前备份",
        )
    except Exception as exc:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
            cleanup_unrecorded_table_backup(db, conn, datasource.db_type, backup)
        raise FormFillError(f"生成回写前备份失败：{exc}") from exc
    finally:
        if conn:
            conn.close()

    writeback_preview["backup"] = {
        "backup_version_no": backup.version_no,
        "backup_table_name": backup.table_name,
        "record_count": backup.record_count,
        "writeback_batch_no": writeback_batch_no,
    }
    writeback_preview["next_step"] = "manual_confirm_writeback"
    audit = _submission_period_audit_payload(
        _get_task_for_submission(db, row),
        row,
        stage="writeback_backup",
    )
    writeback_preview["period_audit"] = audit
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.writeback_batch_no = writeback_batch_no
    row.diff_json = _json_dumps(diff)
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    return row


def execute_submission_writeback(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")
    if row.status != "approved":
        raise FormFillError("只有已审核通过且未回写的填报提交可以执行回写")
    diff = _json_loads(row.diff_json, {})
    writeback_preview = diff.get("writeback_preview") if isinstance(diff, dict) else None
    if not isinstance(writeback_preview, dict) or not writeback_preview.get("can_writeback"):
        raise FormFillError("请先生成通过校验的回写预演")
    backup_info = writeback_preview.get("backup")
    if not isinstance(backup_info, dict) or not backup_info.get("backup_version_no"):
        raise FormFillError("请先生成回写前备份")

    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError("纳管表不存在", 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if datasource is None:
        raise FormFillError("数据源不存在或未启用", 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()

    data = _json_loads(row.data_json, {})
    operation_type = writeback_preview.get("operation_type")
    writeback_batch_no = row.writeback_batch_no or backup_info.get("writeback_batch_no") or generate_batch_no("FFWB")
    started_at = _now_bjt()
    conn = None
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            decrypt_password(datasource.password_encrypted),
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
        )
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        if operation_type == "insert_candidate":
            result = _execute_form_insert(
                cur,
                db_type=datasource.db_type,
                table_qt=table_qt,
                fields=fields,
                data=data,
                writeback_preview=writeback_preview,
            )
            inserted_count = 1
            updated_count = 0
        elif operation_type == "update_candidate":
            result = _execute_form_update(
                cur,
                db_type=datasource.db_type,
                table_qt=table_qt,
                data=data,
                writeback_preview=writeback_preview,
            )
            inserted_count = 0
            updated_count = 1
        else:
            raise FormFillError("当前预演结果不支持执行回写")
        conn.commit()
    except FormFillError:
        if conn:
            conn.rollback()
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        raise FormFillError(f"执行填报回写失败：{exc}") from exc
    finally:
        if conn:
            conn.close()

    finished_at = _now_bjt()
    task = _get_task_for_submission(db, row)
    audit = _submission_period_audit_payload(
        task,
        row,
        stage="writeback_execute",
    )
    period_note = ""
    if audit.get("is_backfill"):
        period_note = f"（补填周期：{audit.get('submission_period_label') or '-'}）"
    record_writeback_activity(
        db,
        table_config,
        writeback_batch_no=writeback_batch_no,
        backup_version_no=str(backup_info.get("backup_version_no")),
        total_row_count=1,
        success_row_count=1,
        failed_row_count=0,
        inserted_row_count=inserted_count,
        updated_row_count=updated_count,
        status="success",
        message=f"填报回写成功 1 行：提交 {row.submission_code}，任务 {task.task_name}{period_note}",
        failed_details=[],
        change_logs=result["change_logs"],
        operator_user=_username(user),
        started_at=started_at,
        finished_at=finished_at,
        operation_module="填报管理",
        operation_type="执行填报回写",
        operation_message=f"填报回写 {writeback_batch_no}，提交 {row.submission_code}，备份 {backup_info.get('backup_version_no')}{period_note}",
        notification_title="填报回写完成",
        notification_message=(
            f"填报【{form.form_name}】已回写到【{table_config.table_alias or table_config.table_name}】{period_note}"
        ),
    )
    writeback_preview["will_write"] = True
    writeback_preview["period_audit"] = audit
    writeback_preview["executed"] = {
        "status": "success",
        "operation_type": operation_type,
        "writeback_batch_no": writeback_batch_no,
        "backup_version_no": backup_info.get("backup_version_no"),
        "inserted_row_count": inserted_count,
        "updated_row_count": updated_count,
        "finished_at": finished_at.isoformat(),
        "period_audit": audit,
    }
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.status = "written_back"
    row.writeback_batch_no = writeback_batch_no
    row.diff_json = _json_dumps(diff)
    row.updated_by = _username(user)
    row.updated_at = finished_at
    _sync_assignee_on_submission(db, task, row, new_status="written_back")
    return row


def build_form_schema_from_table(db: Session, table_config_id: int) -> dict[str, Any]:
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
        FieldConfig.is_displayed == 1,
    ).order_by(FieldConfig.field_order_no.asc()).all()
    return {
        "version": 1,
        "source": "field_config",
        "fields": [
            {
                "field_name": field.field_name,
                "field_alias": field.field_alias or field.field_name,
                "db_data_type": field.db_data_type,
                "display_type": field.default_display_type or "text",
                "required": bool(field.is_required),
                "editable": bool(field.is_editable),
                "primary_key": bool(field.is_primary_key),
                "system_field": bool(field.is_system_field),
                "enum_options": _json_loads(field.enum_options_json, []),
                "validation_rule": _json_loads(field.validation_rule_json, {}),
                "order_no": field.field_order_no,
            }
            for field in fields
        ],
    }


def form_to_item(db: Session, row: ProjectForm, *, user: UserAccount, include_schema: bool = True) -> dict[str, Any]:
    table = db.query(TableConfig).filter(TableConfig.id == row.table_config_id).first()
    item = {
        "id": row.id,
        "project_id": row.project_id,
        "folder_id": row.folder_id,
        "table_config_id": row.table_config_id,
        "table_name": table.table_name if table else None,
        "table_alias": table.table_alias if table else None,
        "form_code": row.form_code,
        "form_name": row.form_name,
        "form_type": row.form_type,
        "submit_mode": row.submit_mode,
        "status": row.status,
        "remark": row.remark,
        "effective_actions": _visible_actions_for_form(db, user, row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if include_schema:
        item["form_schema"] = _json_loads(row.form_schema_json, {})
    return item


def task_to_item(db: Session, row: FormFillTask, *, user: UserAccount) -> dict[str, Any]:
    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id).first()
    target_ids = _task_target_folder_ids(row)
    period = _task_current_period(row)
    period_state, period_policy = _task_period_state(row, period)
    submission_query = db.query(FormSubmission).filter(
        FormSubmission.task_id == row.id,
        FormSubmission.is_deleted == 0,
    )
    submission_query = _filter_submission_period(
        submission_query,
        period_start=period["period_start"],
        period_end=period["period_end"],
    )
    submission_rows = submission_query.all()
    visible_submissions = [item for item in submission_rows if _can_see_submission(db, user, item)]
    status_counts: dict[str, int] = {}
    latest_time = None
    for item in visible_submissions:
        status_counts[item.status] = status_counts.get(item.status, 0) + 1
        candidate_time = _submission_activity_time(item)
        if candidate_time and (latest_time is None or candidate_time > latest_time):
            latest_time = candidate_time
    return {
        "id": row.id,
        "project_id": row.project_id,
        "form_id": row.form_id,
        "form_name": form.form_name if form else None,
        "task_code": row.task_code,
        "task_name": row.task_name,
        "target_folder_ids": target_ids,
        "cycle_type": row.cycle_type,
        "due_at": row.due_at.isoformat() if row.due_at else None,
        "current_period_key": period["period_key"],
        "current_period_label": period["period_label"],
        "current_period_start": period["period_start"].isoformat() if period["period_start"] else None,
        "current_period_end": period["period_end"].isoformat() if period["period_end"] else None,
        "current_due_at": period["due_at"].isoformat() if period["due_at"] else None,
        "current_period_overdue": period["is_overdue"],
        "current_period_state": period_state,
        "current_period_policy": period_policy,
        "status": row.status,
        "submit_policy": row.submit_policy,
        "remark": row.remark,
        "submission_total": len(visible_submissions),
        "submission_status_counts": status_counts,
        "latest_submission_at": latest_time.isoformat() if latest_time else None,
        "effective_actions": _visible_actions_for_task(db, user, row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def submission_to_item(
    row: FormSubmission,
    *,
    db: Optional[Session] = None,
    user: Optional[UserAccount] = None,
    include_data: bool = True,
) -> dict[str, Any]:
    item = {
        "id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "form_id": row.form_id,
        "folder_id": row.folder_id,
        "submission_code": row.submission_code,
        "submitter_user": row.submitter_user,
        "status": row.status,
        "diff": _json_loads(row.diff_json, None),
        "validation_result": _json_loads(row.validation_result_json, None),
        "writeback_batch_no": row.writeback_batch_no,
        "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "review_comment": row.review_comment,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if db is not None:
        form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id).first()
        task = db.query(FormFillTask).filter(FormFillTask.id == row.task_id).first()
        item["form_name"] = form.form_name if form else None
        item["task_name"] = task.task_name if task else None
        if user is not None:
            item["effective_actions"] = _visible_actions_for_submission(db, user, row)
        if task:
            item.update(_submission_period_info(task, row))
        if include_data and form:
            item["form_schema"] = _json_loads(form.form_schema_json, {})
    if include_data:
        item["data"] = _json_loads(row.data_json, {})
    return item


def _normalize_period_scope(value: Optional[str]) -> Optional[str]:
    scope = (value or "").strip().lower()
    if not scope or scope == "all":
        return None
    if scope not in {"current", "backfill"}:
        raise FormFillError("周期筛选不合法")
    return scope


def _filter_submission_items_by_period(
    items: list[dict[str, Any]],
    *,
    period_scope: Optional[str],
    period_key: Optional[str],
) -> list[dict[str, Any]]:
    result = items
    if period_key:
        result = [item for item in result if item.get("submission_period_key") == period_key]
    if period_scope == "current":
        result = [item for item in result if item.get("is_current_period_submission") is not False]
    elif period_scope == "backfill":
        result = [item for item in result if item.get("is_current_period_submission") is False]
    return result


def _build_submission_period_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    periods: dict[str, dict[str, Any]] = {}
    current_count = 0
    backfill_count = 0
    latest_activity_at = None

    for item in items:
        status = str(item.get("status") or "")
        if status:
            status_counts[status] = status_counts.get(status, 0) + 1
        is_current = item.get("is_current_period_submission") is not False
        if is_current:
            current_count += 1
        else:
            backfill_count += 1
        activity_at = item.get("activity_at") or item.get("submitted_at") or item.get("updated_at") or item.get("created_at")
        if activity_at and (latest_activity_at is None or str(activity_at) > str(latest_activity_at)):
            latest_activity_at = activity_at

        period_key = str(item.get("submission_period_key") or "unknown")
        period = periods.get(period_key)
        if period is None:
            period = {
                "period_key": period_key,
                "period_label": item.get("submission_period_label") or period_key,
                "period_start": item.get("submission_period_start"),
                "period_end": item.get("submission_period_end"),
                "period_due_at": item.get("submission_period_due_at"),
                "total": 0,
                "current_count": 0,
                "backfill_count": 0,
                "status_counts": {},
                "latest_activity_at": None,
            }
            periods[period_key] = period
        period["total"] += 1
        if is_current:
            period["current_count"] += 1
        else:
            period["backfill_count"] += 1
        if status:
            period["status_counts"][status] = period["status_counts"].get(status, 0) + 1
        if activity_at and (period["latest_activity_at"] is None or str(activity_at) > str(period["latest_activity_at"])):
            period["latest_activity_at"] = activity_at

    period_items = sorted(
        periods.values(),
        key=lambda item: str(item.get("latest_activity_at") or ""),
        reverse=True,
    )
    return {
        "total": len(items),
        "current_period_count": current_count,
        "backfill_count": backfill_count,
        "status_counts": status_counts,
        "latest_activity_at": latest_activity_at,
        "periods": period_items,
    }


def _prepare_submission_payload(
    db: Session,
    *,
    form_id: int,
    data: dict[str, Any],
    validation_result: Optional[dict[str, Any]],
    block_invalid: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError("填报表单不存在", 404)
    # P1: designer-mode forms validate via the field-rule engine; legacy schema-mode
    # forms fall through to the unchanged path below (byte-for-byte identical behavior).
    if form.current_version_id and form.design_mode == "designer":
        return _prepare_designer_submission(db, form, data or {}, validation_result, block_invalid)
    schema = _json_loads(form.form_schema_json, {})
    prepared_data = _normalize_submission_data(schema, data or {})
    validation = _validate_submission_data(schema, prepared_data)
    if validation_result:
        validation["external_validation"] = validation_result
    diff = _build_submission_preview(schema, prepared_data, validation)
    if block_invalid and not validation.get("valid", False):
        errors = validation.get("errors") or []
        first_error = errors[0].get("message") if errors else "请检查必填项和字段格式"
        raise FormFillError(f"填报数据校验未通过：{first_error}", 400)
    return prepared_data, validation, diff


def _prepare_designer_submission(
    db: Session,
    form: ProjectForm,
    data: dict[str, Any],
    validation_result: Optional[dict[str, Any]],
    block_invalid: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Designer-mode submission: apply defaults + validate via the field-rule engine.

    Incoming `data` is keyed by field_key; prepared_data is re-keyed by the physical
    column (db_mapping_field) so the downstream writeback path is unchanged.
    """
    from app.services import form_validation
    from app.services.form_design import load_active_field_rules

    fields, rules = load_active_field_rules(db, form)
    if not fields:
        raise FormFillError("表单设计版本无可用字段", 400)

    enriched = form_validation.apply_defaults(fields, data)
    validation = form_validation.validate_row(fields, rules, enriched)
    if validation_result:
        validation["external_validation"] = validation_result

    key_to_col = {f["field_key"]: f["db_mapping_field"] for f in fields}
    prepared_data: dict[str, Any] = {}
    for field in fields:
        key = field["field_key"]
        if key in enriched:
            value = enriched[key]
            prepared_data[key_to_col[key]] = None if value == "" else value

    diff = {
        "mode": "designer",
        "fields": [
            {"field_key": f["field_key"], "db_field": f["db_mapping_field"], "value": enriched.get(f["field_key"])}
            for f in fields
        ],
    }

    if block_invalid and not validation.get("valid", False):
        errors = validation.get("errors") or []
        first_error = errors[0].get("message") if errors else "请检查必填项和字段格式"
        raise FormFillError(f"填报数据校验未通过：{first_error}", 400)
    return prepared_data, validation, diff


def _normalize_submission_data(schema: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    fields = _schema_fields(schema)
    known_names = {str(field.get("field_name")) for field in fields if field.get("field_name")}
    normalized: dict[str, Any] = {}
    for field in fields:
        name = str(field.get("field_name") or "")
        if not name or name not in data:
            continue
        value = data.get(name)
        normalized[name] = None if value == "" else value
    for key, value in (data or {}).items():
        if key not in known_names:
            normalized[key] = value
    return normalized


def _validate_submission_data(schema: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    fields = _schema_fields(schema)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    fillable_count = 0
    required_count = 0
    filled_count = 0
    known_names: set[str] = set()

    for field in fields:
        name = str(field.get("field_name") or "")
        if not name:
            continue
        known_names.add(name)
        alias = field.get("field_alias") or name
        fillable = _is_fillable_field(field)
        required = bool(field.get("required")) and fillable
        value = data.get(name)
        if fillable:
            fillable_count += 1
        if required:
            required_count += 1
        if not _is_empty(value):
            filled_count += 1

        if required and _is_empty(value):
            errors.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}为必填项",
            })
            continue
        if not _is_empty(value) and not fillable:
            warnings.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}是只读或系统字段，正式回写前需再次确认",
            })
        if not _is_empty(value) and _is_number_field(field) and not _can_parse_number(value):
            errors.append({
                "field_name": name,
                "field_alias": alias,
                "message": f"{alias}必须是数字",
            })

    for key in data.keys():
        if key not in known_names:
            warnings.append({
                "field_name": key,
                "field_alias": key,
                "message": f"{key}不在当前表单字段中",
            })

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "field_count": len(fields),
            "fillable_count": fillable_count,
            "required_count": required_count,
            "filled_count": filled_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


def _build_submission_preview(
    schema: dict[str, Any],
    data: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    known_names: set[str] = set()
    for field in _schema_fields(schema):
        name = str(field.get("field_name") or "")
        if not name:
            continue
        known_names.add(name)
        value = data.get(name)
        fields.append({
            "field_name": name,
            "field_alias": field.get("field_alias") or name,
            "db_data_type": field.get("db_data_type"),
            "display_type": field.get("display_type"),
            "required": bool(field.get("required")),
            "editable": bool(field.get("editable")),
            "primary_key": bool(field.get("primary_key")),
            "system_field": bool(field.get("system_field")),
            "submitted": name in data,
            "value": value,
            "status": "empty" if _is_empty(value) else ("editable" if _is_fillable_field(field) else "readonly"),
        })
    for key, value in data.items():
        if key not in known_names:
            fields.append({
                "field_name": key,
                "field_alias": key,
                "submitted": True,
                "value": value,
                "status": "unknown",
            })
    summary = dict(validation.get("summary") or {})
    summary["mode"] = "schema_preview"
    summary["submitted_field_count"] = sum(1 for item in fields if item.get("submitted") and not _is_empty(item.get("value")))
    return {
        "mode": "schema_preview",
        "summary": summary,
        "fields": fields,
    }


def _build_writeback_preview(
    *,
    table_config: TableConfig,
    fields: list[FieldConfig],
    schema: dict[str, Any],
    data: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    primary_key_fields = _primary_key_fields(table_config, fields)
    field_map = {field.field_name: field for field in fields}
    missing_pk_fields = [field for field in primary_key_fields if _is_empty(data.get(field))]
    auto_generated_pk_fields = [
        name for name in missing_pk_fields
        if name in field_map and (not bool(field_map[name].is_editable) or bool(field_map[name].is_system_field))
    ]
    blocking_missing_pk_fields = [name for name in missing_pk_fields if name not in auto_generated_pk_fields]
    schema_field_names = {str(field.get("field_name")) for field in _schema_fields(schema) if field.get("field_name")}
    writable_fields: list[dict[str, Any]] = []
    identity_fields: list[dict[str, Any]] = []
    readonly_fields: list[str] = []
    unknown_fields: list[str] = []
    for name, value in data.items():
        field = field_map.get(name)
        if field is None:
            unknown_fields.append(name)
            continue
        if not schema_field_names or name in schema_field_names:
            if name in primary_key_fields:
                identity_fields.append({
                    "field_name": name,
                    "field_alias": field.field_alias or name,
                    "value": value,
                })
                continue
            if bool(field.is_editable) and not bool(field.is_system_field):
                writable_fields.append({
                    "field_name": name,
                    "field_alias": field.field_alias or name,
                    "value": value,
                    "primary_key": name in primary_key_fields,
                })
            else:
                readonly_fields.append(name)
    can_writeback = (
        bool(table_config.allow_import_writeback)
        and validation.get("valid", False)
        and not blocking_missing_pk_fields
        and bool(writable_fields)
    )
    if blocking_missing_pk_fields:
        operation_type = "needs_primary_key"
        risk_level = "high"
    elif not table_config.allow_import_writeback:
        operation_type = "writeback_disabled"
        risk_level = "high"
    elif not writable_fields:
        operation_type = "no_writable_fields"
        risk_level = "medium"
    elif auto_generated_pk_fields:
        operation_type = "insert_candidate"
        risk_level = "medium"
    else:
        operation_type = "update_candidate"
        risk_level = "medium"
    return {
        "mode": "writeback_preflight",
        "will_write": False,
        "can_writeback": can_writeback,
        "operation_type": operation_type,
        "risk_level": risk_level,
        "target": {
            "table_config_id": table_config.id,
            "table_name": table_config.table_name,
            "table_alias": table_config.table_alias,
            "primary_key_fields": primary_key_fields,
        },
        "summary": {
            "submitted_field_count": len([value for value in data.values() if not _is_empty(value)]),
            "writable_field_count": len(writable_fields),
            "missing_primary_key_count": len(blocking_missing_pk_fields),
            "auto_generated_primary_key_count": len(auto_generated_pk_fields),
            "readonly_field_count": len(readonly_fields),
            "unknown_field_count": len(unknown_fields),
            "requires_backup": True,
            "requires_audit": True,
            "requires_manual_confirm": True,
        },
        "identity_fields": identity_fields,
        "missing_primary_key_fields": blocking_missing_pk_fields,
        "auto_generated_primary_key_fields": auto_generated_pk_fields,
        "writable_fields": writable_fields,
        "readonly_fields": readonly_fields,
        "unknown_fields": unknown_fields,
        "next_step": "preview_then_backup_then_writeback",
    }


def _primary_key_fields(table_config: TableConfig, fields: list[FieldConfig]) -> list[str]:
    configured = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]
    if configured:
        return configured
    return [field.field_name for field in fields if bool(field.is_primary_key)]


def _execute_form_insert(
    cur,
    *,
    db_type: str,
    table_qt: str,
    fields: list[FieldConfig],
    data: dict[str, Any],
    writeback_preview: dict[str, Any],
) -> dict[str, Any]:
    auto_pk_fields = set(writeback_preview.get("auto_generated_primary_key_fields") or [])
    field_order = [field.field_name for field in fields]
    writable_names = {item.get("field_name") for item in writeback_preview.get("writable_fields") or []}
    identity_names = {
        item.get("field_name")
        for item in writeback_preview.get("identity_fields") or []
        if item.get("field_name") not in auto_pk_fields
    }
    insert_names = [
        name for name in field_order
        if name in data and name not in auto_pk_fields and (name in writable_names or name in identity_names)
    ]
    if not insert_names:
        raise FormFillError("没有可写入字段")
    values = [_clean_write_value(data.get(name)) for name in insert_names]
    col_sql = ", ".join(quote_col(db_type, name) for name in insert_names)
    ph_sql = ", ".join([placeholder(db_type)] * len(insert_names))
    exec_sql(cur, db_type, f"INSERT INTO {table_qt} ({col_sql}) VALUES ({ph_sql})", values)
    pk_key = "|".join(str(data.get(item.get("field_name"), "") or "") for item in writeback_preview.get("identity_fields") or []) or "auto"
    return {"change_logs": _build_form_change_logs(insert_names, [None] * len(insert_names), values, pk_key, "insert")}


def _execute_form_update(
    cur,
    *,
    db_type: str,
    table_qt: str,
    data: dict[str, Any],
    writeback_preview: dict[str, Any],
) -> dict[str, Any]:
    writable_names = [item.get("field_name") for item in writeback_preview.get("writable_fields") or [] if item.get("field_name")]
    identity_values = {
        item.get("field_name"): item.get("value")
        for item in writeback_preview.get("identity_fields") or []
        if item.get("field_name")
    }
    if not writable_names:
        raise FormFillError("没有可更新字段")
    if not identity_values:
        raise FormFillError("缺少更新定位主键")
    ph = placeholder(db_type)
    where_parts = []
    where_params = []
    pk_key_parts = []
    for name, value in identity_values.items():
        where_parts.append(f"{quote_col(db_type, name)} = {ph}")
        where_params.append(value)
        pk_key_parts.append(str(value))
    where_sql = " AND ".join(where_parts)
    old_cols_sql = ", ".join(quote_col(db_type, name) for name in writable_names)
    exec_sql(cur, db_type, f"SELECT {old_cols_sql} FROM {table_qt} WHERE {where_sql}", where_params)
    old_row = cur.fetchone()
    if old_row is None:
        raise FormFillError("未找到待更新记录")
    set_sql = ", ".join(f"{quote_col(db_type, name)} = {ph}" for name in writable_names)
    values = [_clean_write_value(data.get(name)) for name in writable_names]
    exec_sql(cur, db_type, f"UPDATE {table_qt} SET {set_sql} WHERE {where_sql}", values + where_params)
    old_values = [old_row[idx] for idx in range(len(writable_names))]
    return {
        "change_logs": _build_form_change_logs(
            writable_names,
            old_values,
            values,
            "|".join(pk_key_parts),
            "update",
        )
    }


def _clean_write_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped != "" else None
    return value


def _build_form_change_logs(
    field_names: list[str],
    old_values: list[Any],
    new_values: list[Any],
    pk_key: str,
    change_type: str,
) -> list[dict[str, Any]]:
    logs = []
    for idx, field_name in enumerate(field_names):
        old_value = old_values[idx] if idx < len(old_values) else None
        new_value = new_values[idx] if idx < len(new_values) else None
        if change_type == "update" and str(old_value) == str(new_value):
            continue
        logs.append({
            "row_pk_value": pk_key,
            "field_name": field_name,
            "old_value": None if old_value is None else str(old_value),
            "new_value": None if new_value is None else str(new_value),
            "change_type": change_type,
        })
    return logs


def _schema_fields(schema: dict[str, Any]) -> list[dict[str, Any]]:
    fields = schema.get("fields") if isinstance(schema, dict) else []
    if not isinstance(fields, list):
        return []
    return [field for field in fields if isinstance(field, dict)]


def _is_fillable_field(field: dict[str, Any]) -> bool:
    return bool(field.get("editable")) and not bool(field.get("system_field"))


def _is_number_field(field: dict[str, Any]) -> bool:
    data_type = str(field.get("db_data_type") or "").lower()
    display_type = str(field.get("display_type") or "").lower()
    return display_type in {"number", "input_number"} or any(token in data_type for token in ("int", "decimal", "numeric", "float", "double", "real"))


def _can_parse_number(value: Any) -> bool:
    try:
        float(value)
        return True
    except Exception:
        return False


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _can_see_form(db: Session, user: UserAccount, form: ProjectForm) -> bool:
    return bool(_visible_actions_for_form(db, user, form))


def _can_see_form_via_assigned_task(db: Session, user: UserAccount, form: ProjectForm) -> bool:
    tasks = db.query(FormFillTask).filter(
        FormFillTask.project_id == form.project_id,
        FormFillTask.form_id == form.id,
        FormFillTask.is_deleted == 0,
    ).all()
    return any(_can_see_task(db, user, task) for task in tasks)


def _visible_actions_for_form(db: Session, user: UserAccount, form: ProjectForm) -> list[str]:
    actions = set(resolve_resource_actions(
        db,
        user=user,
        project_id=form.project_id,
        resource_type="form",
        resource_id=form.id,
    ))
    return sorted(actions.intersection(VISIBLE_FORM_ACTIONS))


def _can_see_task(db: Session, user: UserAccount, task: FormFillTask) -> bool:
    return bool(_visible_actions_for_task(db, user, task))


def _visible_actions_for_task(db: Session, user: UserAccount, task: FormFillTask) -> list[str]:
    if is_admin_scope(user):
        return sorted(VISIBLE_TASK_ACTIONS)
    visible = set()
    for folder_id in _task_target_folder_ids(task):
        for action in VISIBLE_TASK_ACTIONS:
            if has_folder_permission(db, user=user, project_id=task.project_id, folder_id=folder_id, action=action):
                visible.add(action)
    return sorted(visible)


def _can_see_submission(db: Session, user: UserAccount, row: FormSubmission) -> bool:
    if row.submitter_user == _username(user):
        return has_folder_permission(db, user=user, project_id=row.project_id, folder_id=row.folder_id, action="fill") or has_folder_permission(db, user=user, project_id=row.project_id, folder_id=row.folder_id, action="submit")
    return is_admin_scope(user) or has_folder_permission(
        db,
        user=user,
        project_id=row.project_id,
        folder_id=row.folder_id,
        action="approve",
    ) or has_folder_permission(
        db,
        user=user,
        project_id=row.project_id,
        folder_id=row.folder_id,
        action="writeback",
    ) or has_folder_permission(
        db,
        user=user,
        project_id=row.project_id,
        folder_id=row.folder_id,
        action="manage_form",
    )


def _visible_actions_for_submission(db: Session, user: UserAccount, row: FormSubmission) -> list[str]:
    if is_admin_scope(user):
        return sorted({"fill", "submit", "approve", "writeback", "manage_form"})
    actions = set()
    for action in ("fill", "submit", "approve", "writeback", "manage_form"):
        if has_folder_permission(db, user=user, project_id=row.project_id, folder_id=row.folder_id, action=action):
            actions.add(action)
    return sorted(actions)


def _get_submission_for_owner(db: Session, user: UserAccount, submission_id: int) -> FormSubmission:
    row = db.query(FormSubmission).filter(
        FormSubmission.id == submission_id,
        FormSubmission.is_deleted == 0,
    ).first()
    if row is None:
        raise FormFillError("填报提交不存在", 404)
    if row.submitter_user != _username(user):
        raise FormFillError("只能修改自己的填报提交", 403)
    return row


def _get_table_config(db: Session, table_config_id: int, project_id: int) -> TableConfig:
    row = db.query(TableConfig).filter(
        TableConfig.id == table_config_id,
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    ).first()
    if row is None:
        raise FormFillError("纳管表不存在", 404)
    if row.project_id and row.project_id != project_id:
        raise FormFillError("纳管表不属于当前项目", 400)
    return row


def _resolve_form_folder_id(
    db: Session,
    project_id: int,
    folder_id: Optional[int],
    table_config_id: int,
) -> int:
    if folder_id is not None:
        _ensure_folder_exists(db, project_id, folder_id)
        return folder_id
    binding = db.query(ProjectResourceBinding.folder_id).filter(
        ProjectResourceBinding.project_id == project_id,
        ProjectResourceBinding.resource_type == "table_config",
        ProjectResourceBinding.resource_id == table_config_id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    if binding and binding[0] is not None:
        return int(binding[0])
    root = ensure_project_root_folder(db, project_id)
    return root.id


def _ensure_form_action(db: Session, user: UserAccount, form: ProjectForm, action: str) -> None:
    if not has_resource_permission(
        db,
        user=user,
        project_id=form.project_id,
        resource_type="form",
        resource_id=form.id,
        action=action,
    ):
        raise FormFillError("无权操作该填报表单", 403)


def _ensure_folder_action(
    db: Session,
    user: UserAccount,
    project_id: int,
    folder_id: Optional[int],
    action: str,
) -> None:
    if not has_folder_permission(db, user=user, project_id=project_id, folder_id=folder_id, action=action):
        raise FormFillError("无权操作该项目文件夹范围", 403)


def _ensure_folder_exists(db: Session, project_id: int, folder_id: Optional[int]) -> None:
    if folder_id is None:
        return
    exists = db.query(ProjectFolder.id).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    if exists is None:
        raise FormFillError("项目文件夹不存在", 404)


def _upsert_resource_binding(
    db: Session,
    *,
    project_id: int,
    folder_id: Optional[int],
    resource_type: str,
    resource_id: int,
    display_name: str,
    operator: str,
) -> ProjectResourceBinding:
    row = db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.project_id == project_id,
        ProjectResourceBinding.resource_type == resource_type,
        ProjectResourceBinding.resource_id == resource_id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    if row is None:
        row = ProjectResourceBinding(
            project_id=project_id,
            folder_id=folder_id,
            resource_type=resource_type,
            resource_id=resource_id,
            display_name=display_name,
            created_by=operator,
            updated_by=operator,
        )
        db.add(row)
        db.flush()
        return row
    row.folder_id = folder_id
    row.display_name = display_name
    row.updated_by = operator
    row.updated_at = _now_bjt()
    return row


def _task_target_folder_ids(task: FormFillTask) -> list[int]:
    return _normalize_folder_ids(_json_loads(task.target_folder_ids_json, []))


def _task_current_period(task: FormFillTask, *, now: Optional[datetime] = None) -> dict[str, Any]:
    current = _coerce_bjt(now or _now_bjt()) or _now_bjt()
    due_template = _coerce_bjt(task.due_at)
    cycle = (task.cycle_type or "once").lower()
    if due_template is None or cycle in {"", "once", "one_time"}:
        return {
            "period_key": "once",
            "period_label": "一次性",
            "period_start": None,
            "period_end": None,
            "due_at": due_template,
            "is_overdue": bool(due_template and due_template < current),
        }

    if cycle == "daily":
        base_date = due_template.date() if current.date() < due_template.date() else current.date()
        period_start = datetime.combine(base_date, datetime.min.time(), tzinfo=current.tzinfo)
        period_end = period_start + timedelta(days=1)
        due_at = period_start.replace(
            hour=due_template.hour,
            minute=due_template.minute,
            second=due_template.second,
            microsecond=due_template.microsecond,
        )
        return _period_payload(cycle, period_start, period_end, due_at, current, period_start.strftime("%Y-%m-%d"))

    if cycle == "weekly":
        current_week_start = datetime.combine(
            (current - timedelta(days=current.weekday())).date(),
            datetime.min.time(),
            tzinfo=current.tzinfo,
        )
        anchor_week_start = datetime.combine(
            (due_template - timedelta(days=due_template.weekday())).date(),
            datetime.min.time(),
            tzinfo=current.tzinfo,
        )
        period_start = anchor_week_start if current_week_start < anchor_week_start else current_week_start
        period_end = period_start + timedelta(days=7)
        due_at = period_start + timedelta(days=due_template.weekday())
        due_at = due_at.replace(
            hour=due_template.hour,
            minute=due_template.minute,
            second=due_template.second,
            microsecond=due_template.microsecond,
        )
        year, week_no, _ = period_start.isocalendar()
        label = f"{year}年第{week_no:02d}周"
        return _period_payload(cycle, period_start, period_end, due_at, current, label)

    if cycle == "monthly":
        anchor_month_start = datetime(due_template.year, due_template.month, 1, tzinfo=current.tzinfo)
        current_month_start = datetime(current.year, current.month, 1, tzinfo=current.tzinfo)
        period_start = anchor_month_start if current_month_start < anchor_month_start else current_month_start
        if period_start.month == 12:
            period_end = datetime(period_start.year + 1, 1, 1, tzinfo=current.tzinfo)
        else:
            period_end = datetime(period_start.year, period_start.month + 1, 1, tzinfo=current.tzinfo)
        due_day = min(due_template.day, calendar.monthrange(period_start.year, period_start.month)[1])
        due_at = period_start.replace(
            day=due_day,
            hour=due_template.hour,
            minute=due_template.minute,
            second=due_template.second,
            microsecond=due_template.microsecond,
        )
        return _period_payload(cycle, period_start, period_end, due_at, current, period_start.strftime("%Y-%m"))

    return {
        "period_key": cycle,
        "period_label": cycle,
        "period_start": None,
        "period_end": None,
        "due_at": due_template,
        "is_overdue": bool(due_template and due_template < current),
    }


def _period_payload(
    cycle: str,
    period_start: datetime,
    period_end: datetime,
    due_at: datetime,
    now: datetime,
    label: str,
) -> dict[str, Any]:
    return {
        "period_key": f"{cycle}:{label}",
        "period_label": label,
        "period_start": period_start,
        "period_end": period_end,
        "due_at": due_at,
        "is_overdue": due_at < now,
    }


# ── P2: period descriptor (pure) + open/freeze/roll ──

def _normalize_cycle(cycle: Optional[str]) -> str:
    c = (cycle or "once").lower()
    return c if c in {"once", "daily", "weekly", "monthly"} else "once"


def _period_code(cycle: str, period_start: Optional[datetime]) -> str:
    """Stable ASCII period code for UNIQUE(task_id, period_code). once -> constant 'once'."""
    c = _normalize_cycle(cycle)
    if c == "once" or period_start is None:
        return "once"
    if c == "daily":
        return f"daily:{period_start:%Y%m%d}"
    if c == "weekly":
        iso_year, iso_week, _ = period_start.isocalendar()
        return f"weekly:{iso_year}W{iso_week:02d}"
    return f"monthly:{period_start:%Y%m}"


def _period_descriptor(task: FormFillTask, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """The current period rendered as a stable code + window, built on _task_current_period."""
    period = _task_current_period(task, now=now)
    period_start = period.get("period_start")
    cycle = _normalize_cycle(task.cycle_type)
    return {
        "period_code": _period_code(cycle, period_start),
        "period_type": cycle,
        "period_label": period.get("period_label"),
        "period_start": period_start,
        "period_end": period.get("period_end"),
        "due_at": period.get("due_at"),
        "is_overdue": bool(period.get("is_overdue")),
    }


def _frozen_target_total(db: Session, task: FormFillTask, *, action: str = "fill") -> list[int]:
    """Target folders ∩ folders the task creator may `action` — the frozen denominator.

    Uses the task creator's permission scope (stable definition), not the trigger user's."""
    targets = set(_task_target_folder_ids(task))
    if not targets:
        return []
    creator = db.query(UserAccount).filter(UserAccount.username == task.created_by).first()
    if creator is None:
        return []
    permitted = set(list_permitted_folder_ids(db, user=creator, project_id=task.project_id, action=action))
    return sorted(targets & permitted)


def freeze_assignees(
    db: Session, task: FormFillTask, period: FormTaskPeriod, *, folder_ids: list[int], operator: str,
) -> int:
    """Freeze folder assignees for a period. Idempotent (pre-check + UNIQUE backstop)."""
    existing = {
        a.assignee_id
        for a in db.query(FormTaskAssignee).filter(
            FormTaskAssignee.task_id == task.id,
            FormTaskAssignee.period_id == period.id,
            FormTaskAssignee.assignee_type == "folder",
            FormTaskAssignee.is_deleted == 0,
        ).all()
    }
    created = 0
    for folder_id in folder_ids:
        key = str(folder_id)
        if key in existing:
            continue
        db.add(FormTaskAssignee(
            project_id=task.project_id, task_id=task.id, period_id=period.id,
            assignee_type="folder", assignee_id=key, status="pending",
            created_by=operator, updated_by=operator,
        ))
        created += 1
    db.flush()
    return created


def open_period(
    db: Session, task: FormFillTask, *, operator: str,
    now: Optional[datetime] = None, assignee_action: str = "fill",
) -> FormTaskPeriod:
    """Open (or revive) the current period and freeze its assignee snapshot. Idempotent.

    An existing period is never re-frozen: target_total/assignees stay as first computed."""
    desc = _period_descriptor(task, now=now)
    code = desc["period_code"]
    existing = db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id,
        FormTaskPeriod.period_code == code,
        FormTaskPeriod.is_deleted == 0,
    ).first()
    if existing is not None:
        if existing.status in {"closed", "archived"}:
            existing.status = "overdue" if desc["is_overdue"] else "open"
            existing.closed_at = None
            existing.updated_by = operator
            db.flush()
        return existing
    moment = _coerce_bjt(now or _now_bjt()) or _now_bjt()
    frozen_ids = _frozen_target_total(db, task, action=assignee_action)
    period = FormTaskPeriod(
        project_id=task.project_id, task_id=task.id, period_code=code,
        period_label=desc["period_label"], period_type=desc["period_type"],
        period_start=desc["period_start"], period_end=desc["period_end"], due_at=desc["due_at"],
        status="overdue" if desc["is_overdue"] else "open",
        target_total=len(frozen_ids), opened_at=moment,
        created_by=operator, updated_by=operator,
    )
    db.add(period)
    db.flush()
    freeze_assignees(db, task, period, folder_ids=frozen_ids, operator=operator)
    return period


def _close_open_periods(db: Session, task: FormFillTask, *, operator: str, now: Optional[datetime] = None) -> int:
    moment = _coerce_bjt(now or _now_bjt()) or _now_bjt()
    rows = db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id,
        FormTaskPeriod.status.in_(["open", "overdue"]),
        FormTaskPeriod.is_deleted == 0,
    ).all()
    for row in rows:
        row.status = "closed"
        row.closed_at = moment
        row.updated_by = operator
    db.flush()
    return len(rows)


def roll_periods(db: Session, task: FormFillTask, *, operator: str, now: Optional[datetime] = None) -> dict[str, Any]:
    """Close periods whose window has ended, open the current one, mark overdue. No backfill."""
    moment = _coerce_bjt(now or _now_bjt()) or _now_bjt()
    closed: list[str] = []
    expired = db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id,
        FormTaskPeriod.status.in_(["open", "overdue"]),
        FormTaskPeriod.period_end.isnot(None),
        FormTaskPeriod.period_end <= moment,
        FormTaskPeriod.is_deleted == 0,
    ).all()
    for row in expired:
        row.status = "closed"
        row.closed_at = moment
        row.updated_by = operator
        closed.append(row.period_code)
    db.flush()
    current = open_period(db, task, operator=operator, now=moment)
    overdue: list[str] = []
    due = _coerce_bjt(current.due_at)
    if current.status == "open" and due is not None and due < moment:
        current.status = "overdue"
        current.updated_by = operator
        overdue.append(current.period_code)
    db.flush()
    return {"opened": [current.period_code], "closed": closed, "overdue": overdue}


def roll_auto_periods(db: Session, *, project_id: Optional[int] = None, operator: str = "scheduler") -> dict[str, Any]:
    """Roll periods for all running auto_period tasks. Per-task errors are isolated; does not commit."""
    query = db.query(FormFillTask).filter(
        FormFillTask.status == "running",
        FormFillTask.auto_period == 1,
        FormFillTask.is_deleted == 0,
    )
    if project_id:
        query = query.filter(FormFillTask.project_id == project_id)
    result = {"tasks": 0, "opened": 0, "closed": 0, "overdue": 0, "errors": 0}
    for task in query.all():
        try:
            rolled = roll_periods(db, task, operator=operator)
            result["tasks"] += 1
            result["opened"] += len(rolled["opened"])
            result["closed"] += len(rolled["closed"])
            result["overdue"] += len(rolled["overdue"])
        except Exception:
            result["errors"] += 1
    return result


# ── P2: completion-rate / integrity / periods aggregation + assignee status sync ──

_COMPLETED_ASSIGNEE_STATUSES = {"submitted", "approved", "written_back"}


def _resolve_period_for_submission(db: Session, task: FormFillTask, submission: FormSubmission):
    """The persisted period a submission belongs to (by its activity time), or None for legacy tasks."""
    if not getattr(task, "auto_period", 0):
        return None
    activity = _submission_activity_time(submission) or _now_bjt()
    desc = _period_descriptor(task, now=activity)
    return db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id,
        FormTaskPeriod.period_code == desc["period_code"],
        FormTaskPeriod.is_deleted == 0,
    ).first()


def _sync_assignee_on_submission(db: Session, task: FormFillTask, submission: FormSubmission, *, new_status: str) -> None:
    """Update the frozen folder-assignee's status on a submission state change.
    No-op for legacy tasks (no snapshot) or folders not in the frozen set (added mid-period)."""
    if submission.folder_id is None:
        return
    period = _resolve_period_for_submission(db, task, submission)
    if period is None:
        return
    assignee = db.query(FormTaskAssignee).filter(
        FormTaskAssignee.task_id == task.id,
        FormTaskAssignee.period_id == period.id,
        FormTaskAssignee.assignee_type == "folder",
        FormTaskAssignee.assignee_id == str(submission.folder_id),
        FormTaskAssignee.is_deleted == 0,
    ).first()
    if assignee is None or assignee.status == new_status or assignee.status == "exempt":
        return
    assignee.status = new_status
    assignee.last_submission_ref = submission.submission_code
    assignee.last_activity_at = _now_bjt()
    assignee.updated_by = submission.updated_by or "system"
    db.flush()


def _resolve_completion_period(db: Session, task: FormFillTask, period_id: Optional[int]):
    if period_id:
        return db.query(FormTaskPeriod).filter(
            FormTaskPeriod.id == period_id, FormTaskPeriod.task_id == task.id,
            FormTaskPeriod.is_deleted == 0,
        ).first()
    desc = _period_descriptor(task)
    return db.query(FormTaskPeriod).filter(
        FormTaskPeriod.task_id == task.id, FormTaskPeriod.period_code == desc["period_code"],
        FormTaskPeriod.is_deleted == 0,
    ).first()


def _period_to_dict(period: FormTaskPeriod) -> dict[str, Any]:
    return {
        "period_id": period.id, "period_code": period.period_code, "period_label": period.period_label,
        "period_type": period.period_type, "status": period.status, "target_total": period.target_total,
        "period_start": period.period_start.isoformat() if period.period_start else None,
        "period_end": period.period_end.isoformat() if period.period_end else None,
        "due_at": period.due_at.isoformat() if period.due_at else None,
        "persisted": True,
    }


def compute_task_completion_rate(db: Session, *, user: UserAccount, task_id: int, period_id: Optional[int] = None) -> dict[str, Any]:
    task = get_form_task(db, user=user, task_id=task_id)  # view-gated
    period = _resolve_completion_period(db, task, period_id)
    assignees = []
    if period is not None:
        assignees = db.query(FormTaskAssignee).filter(
            FormTaskAssignee.period_id == period.id,
            FormTaskAssignee.assignee_type == "folder",
            FormTaskAssignee.is_deleted == 0,
        ).all()
    if assignees:
        counts: dict[str, int] = {}
        for a in assignees:
            counts[a.status] = counts.get(a.status, 0) + 1
        target_total = len(assignees)
        effective = target_total - counts.get("exempt", 0)
        completed = sum(counts.get(s, 0) for s in _COMPLETED_ASSIGNEE_STATUSES)
        return {
            "snapshot": True, "task_id": task.id, "period_id": period.id, "period_code": period.period_code,
            "target_total": target_total, "effective_total": effective, "completed_count": completed,
            "completion_rate": round(completed / effective, 4) if effective else None,
            "status_counts": counts,
            "folders": [{"folder_id": int(a.assignee_id), "status": a.status} for a in assignees],
        }
    # Legacy fallback: no frozen snapshot — derive from submissions in the current window.
    cur = _task_current_period(task)
    target_ids = _task_target_folder_ids(task)
    incomplete = set(_incomplete_task_folder_ids(
        db, task, target_ids, period_start=cur["period_start"], period_end=cur["period_end"]))
    target_total = len(target_ids)
    completed = target_total - len(incomplete)
    return {
        "snapshot": False, "task_id": task.id, "period_id": None, "period_code": cur["period_key"],
        "target_total": target_total, "effective_total": target_total, "completed_count": completed,
        "completion_rate": round(completed / target_total, 4) if target_total else None,
        "status_counts": {},
        "folders": [{"folder_id": fid, "status": "incomplete" if fid in incomplete else "completed"} for fid in target_ids],
    }


def list_task_periods(db: Session, *, user: UserAccount, task_id: int, status: Optional[str] = None) -> dict[str, Any]:
    task = get_form_task(db, user=user, task_id=task_id)
    query = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id, FormTaskPeriod.is_deleted == 0)
    if status:
        query = query.filter(FormTaskPeriod.status == status)
    rows = query.order_by(FormTaskPeriod.period_start.desc(), FormTaskPeriod.id.desc()).all()
    if rows:
        return {"persisted": True, "task_id": task.id, "items": [_period_to_dict(r) for r in rows]}
    cur = _task_current_period(task)
    return {
        "persisted": False, "task_id": task.id,
        "items": [{
            "period_id": None, "period_code": cur["period_key"], "period_label": cur["period_label"],
            "period_type": _normalize_cycle(task.cycle_type), "status": "open",
            "target_total": len(_task_target_folder_ids(task)),
            "period_start": cur["period_start"].isoformat() if cur["period_start"] else None,
            "period_end": cur["period_end"].isoformat() if cur["period_end"] else None,
            "due_at": cur["due_at"].isoformat() if cur["due_at"] else None,
            "persisted": False,
        }],
    }


def compute_task_integrity(db: Session, *, user: UserAccount, task_id: int, period_id: Optional[int] = None) -> dict[str, Any]:
    task = get_form_task(db, user=user, task_id=task_id)
    subs = db.query(FormSubmission).filter(
        FormSubmission.task_id == task.id, FormSubmission.is_deleted == 0).all()
    status_counts: dict[str, int] = {}
    for s in subs:
        status_counts[s.status] = status_counts.get(s.status, 0) + 1
    approved_pending = status_counts.get("approved", 0)
    issues = []
    if approved_pending:
        issues.append({"type": "pending_writeback", "count": approved_pending,
                       "message": f"{approved_pending} 份已审批待回写"})
    return {
        "task_id": task.id, "submission_total": len(subs), "status_counts": status_counts,
        "approved_pending_writeback": approved_pending,
        "written_back": status_counts.get("written_back", 0), "issues": issues,
    }


# ── P3: fill-approval read views (S4) + data-review run/list/resolve (S5) ──

def _approval_to_item(db: Session, rec: FormApprovalRecord, *, user: UserAccount) -> dict[str, Any]:
    sub = db.query(FormSubmission).filter(FormSubmission.id == rec.target_id).first()
    return {
        "id": rec.id, "approval_code": rec.approval_code, "approval_target": rec.approval_target,
        "target_id": rec.target_id, "approval_type": rec.approval_type, "status": rec.status,
        "task_id": rec.task_id, "form_id": rec.form_id, "folder_id": rec.folder_id,
        "requested_by": rec.requested_by,
        "request_time": rec.request_time.isoformat() if rec.request_time else None,
        "approver_user": rec.approver_user,
        "approve_time": rec.approve_time.isoformat() if rec.approve_time else None,
        "decision_comment": rec.decision_comment,
        "row_decisions": _json_loads(rec.row_decisions_json, None),
        "submission": submission_to_item(sub, db=db, user=user) if sub else None,
    }


def list_fill_approvals(db: Session, *, user: UserAccount, project_id: Optional[int] = None,
                        task_id: Optional[int] = None, folder_id: Optional[int] = None,
                        status: Optional[str] = None, mine: bool = False) -> dict[str, Any]:
    resolved_project_id = resolve_project_id(db, project_id)
    query = db.query(FormApprovalRecord).filter(
        FormApprovalRecord.project_id == resolved_project_id, FormApprovalRecord.is_deleted == 0)
    if task_id:
        query = query.filter(FormApprovalRecord.task_id == task_id)
    if folder_id is not None:
        query = query.filter(FormApprovalRecord.folder_id == folder_id)
    if status:
        query = query.filter(FormApprovalRecord.status == status)
    operator = _username(user)
    items = []
    for rec in query.order_by(FormApprovalRecord.id.desc()).all():
        sub = db.query(FormSubmission).filter(FormSubmission.id == rec.target_id).first()
        if sub is None or not _can_see_submission(db, user, sub):
            continue
        if mine and rec.requested_by != operator:
            continue
        items.append(_approval_to_item(db, rec, user=user))
    return {"items": items}


def get_fill_approval(db: Session, *, user: UserAccount, approval_id: int) -> dict[str, Any]:
    rec = db.query(FormApprovalRecord).filter(
        FormApprovalRecord.id == approval_id, FormApprovalRecord.is_deleted == 0).first()
    if rec is None:
        raise FormFillError("审批记录不存在", 404)
    sub = db.query(FormSubmission).filter(FormSubmission.id == rec.target_id).first()
    if sub is None or not _can_see_submission(db, user, sub):
        raise FormFillError("无权查看该审批记录", 403)
    return _approval_to_item(db, rec, user=user)


VALID_REVIEW_TYPE = {"completeness", "consistency", "anomaly", "cross_table"}


def _review_to_item(row: DataReviewRecord) -> dict[str, Any]:
    return {
        "id": row.id, "review_code": row.review_code, "review_scope": row.review_scope,
        "scope_ref_id": row.scope_ref_id, "review_type": row.review_type,
        "review_status": row.review_status, "severity": row.severity, "task_id": row.task_id,
        "finding": _json_loads(row.finding_json, {}), "metric": _json_loads(row.metric_json, {}),
        "reviewer_user": row.reviewer_user,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "remark": row.remark,
    }


def run_data_review(db: Session, *, user: UserAccount, task_id: int, review_type: str,
                    period_id: Optional[int] = None, folder_id: Optional[int] = None) -> DataReviewRecord:
    """Persist a read-only inspection finding. Target business tables are never modified."""
    task = get_form_task(db, user=user, task_id=task_id)  # view-gated
    _ensure_folder_action(db, user, task.project_id, folder_id, "approve")
    if review_type not in VALID_REVIEW_TYPE:
        raise FormFillError("巡检类型不合法")
    finding: dict[str, Any] = {}
    metric: dict[str, Any] = {}
    if review_type == "completeness":
        metric = compute_task_completion_rate(db, user=user, task_id=task_id, period_id=period_id)
        # done = snapshot completed statuses OR the legacy fallback's "completed" label
        done_statuses = _COMPLETED_ASSIGNEE_STATUSES | {"completed"}
        missing = [
            f.get("folder_id") for f in metric.get("folders", [])
            if f.get("status") not in done_statuses and f.get("status") != "exempt"
        ]
        finding = {"missing_folders": missing}
        flagged = bool(missing)
        scope_ref = str(metric.get("period_id") or metric.get("period_code") or task.id)
    elif review_type == "anomaly":
        metric = compute_task_integrity(db, user=user, task_id=task_id, period_id=period_id)
        finding = {"issues": metric.get("issues", [])}
        flagged = bool(metric.get("issues"))
        scope_ref = str(task.id)
    else:  # consistency / cross_table — enum reserved, scan logic TBD
        raise FormFillError("该巡检类型暂未接入扫描逻辑", 400)
    operator = _username(user)
    row = DataReviewRecord(
        project_id=task.project_id, folder_id=folder_id, review_code=_generate_code("DRR"),
        review_scope="task_period", scope_ref_id=scope_ref, review_type=review_type,
        review_status="flagged" if flagged else "passed", task_id=task.id,
        severity="warn" if flagged else "info",
        finding_json=_json_dumps(finding), metric_json=_json_dumps(metric),
        reviewer_user=operator, reviewed_at=_now_bjt(), created_by=operator, updated_by=operator,
    )
    db.add(row)
    db.flush()
    return row


def list_data_reviews(db: Session, *, user: UserAccount, task_id: int,
                      review_status: Optional[str] = None, review_type: Optional[str] = None) -> dict[str, Any]:
    task = get_form_task(db, user=user, task_id=task_id)
    query = db.query(DataReviewRecord).filter(
        DataReviewRecord.task_id == task.id, DataReviewRecord.is_deleted == 0)
    if review_status:
        query = query.filter(DataReviewRecord.review_status == review_status)
    if review_type:
        query = query.filter(DataReviewRecord.review_type == review_type)
    rows = query.order_by(DataReviewRecord.id.desc()).all()
    return {"task_id": task.id, "items": [_review_to_item(r) for r in rows]}


def resolve_data_review(db: Session, *, user: UserAccount, review_id: int,
                        comment: Optional[str] = None) -> DataReviewRecord:
    row = db.query(DataReviewRecord).filter(
        DataReviewRecord.id == review_id, DataReviewRecord.is_deleted == 0).first()
    if row is None:
        raise FormFillError("巡检记录不存在", 404)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "approve")
    if row.review_status == "resolved":
        raise FormFillError("巡检记录已处置", 409)
    if row.review_status != "flagged":
        raise FormFillError("仅 flagged 记录可处置", 400)
    row.review_status = "resolved"
    if comment:
        row.remark = comment
    row.updated_by = _username(user)
    db.flush()
    return row


def _task_period_state(task: FormFillTask, period: dict[str, Any]) -> tuple[str, str]:
    if task.status == "closed":
        return "closed", "任务已关闭，不允许新增或提交。"
    if task.status == "draft":
        return "draft", "任务草稿暂不进入填报。"
    due_at = period.get("due_at")
    if due_at is None:
        return "open", "未设置截止时间，按开放任务处理。"
    if period.get("is_overdue"):
        return "overdue", "已过本期截止时间，仍允许补填；审核和回写前需确认补填口径。"
    return "open", "本期开放中，按当前周期统计提交和提醒。"


def _submission_period_info(task: FormFillTask, row: FormSubmission) -> dict[str, Any]:
    activity_at = _submission_activity_time(row)
    submission_period = _task_current_period(task, now=activity_at) if activity_at else _task_current_period(task)
    current_period = _task_current_period(task)
    is_current_period = submission_period["period_key"] == current_period["period_key"]
    warning = None
    if not is_current_period:
        if row.status in {"submitted", "approved", "written_back"}:
            warning = "该提交属于历史周期，审核或回写前请确认是否按补填处理。"
        elif row.status in {"draft", "returned"}:
            warning = "该草稿属于历史周期；再次提交后会按提交时所在周期重新计入。"
    return {
        "activity_at": activity_at.isoformat() if activity_at else None,
        "submission_period_key": submission_period["period_key"],
        "submission_period_label": submission_period["period_label"],
        "submission_period_start": (
            submission_period["period_start"].isoformat() if submission_period["period_start"] else None
        ),
        "submission_period_end": (
            submission_period["period_end"].isoformat() if submission_period["period_end"] else None
        ),
        "submission_period_due_at": submission_period["due_at"].isoformat() if submission_period["due_at"] else None,
        "is_current_period_submission": is_current_period,
        "period_review_warning": warning,
    }


def _submission_period_audit_payload(
    task: FormFillTask,
    row: FormSubmission,
    *,
    stage: str,
) -> dict[str, Any]:
    info = _submission_period_info(task, row)
    current_period = _task_current_period(task)
    is_current = bool(info.get("is_current_period_submission"))
    return {
        "audit_stage": stage,
        "captured_at": _now_bjt().isoformat(),
        "activity_at": info.get("activity_at"),
        "submission_period_key": info.get("submission_period_key"),
        "submission_period_label": info.get("submission_period_label"),
        "submission_period_start": info.get("submission_period_start"),
        "submission_period_end": info.get("submission_period_end"),
        "submission_period_due_at": info.get("submission_period_due_at"),
        "is_current_period_submission": is_current,
        "is_backfill": not is_current,
        "warning": info.get("period_review_warning"),
        "task_current_period_key": current_period["period_key"],
        "task_current_period_label": current_period["period_label"],
        "task_current_period_start": (
            current_period["period_start"].isoformat() if current_period["period_start"] else None
        ),
        "task_current_period_end": (
            current_period["period_end"].isoformat() if current_period["period_end"] else None
        ),
        "task_current_due_at": current_period["due_at"].isoformat() if current_period["due_at"] else None,
    }


def _attach_submission_period_audit(
    db: Session,
    row: FormSubmission,
    *,
    stage: str,
) -> dict[str, Any]:
    audit = _submission_period_audit_payload(_get_task_for_submission(db, row), row, stage=stage)
    diff = _json_loads(row.diff_json, {})
    if not isinstance(diff, dict):
        diff = {}
    diff["period_audit"] = audit
    writeback_preview = diff.get("writeback_preview")
    if isinstance(writeback_preview, dict):
        writeback_preview["period_audit"] = audit
        diff["writeback_preview"] = writeback_preview
    row.diff_json = _json_dumps(diff)
    return audit


def _get_task_for_submission(db: Session, row: FormSubmission) -> FormFillTask:
    task = db.query(FormFillTask).filter(
        FormFillTask.id == row.task_id,
        FormFillTask.is_deleted == 0,
    ).first()
    if task is None:
        raise FormFillError("填报任务不存在", 404)
    return task


def _ensure_task_accepts_fill(task: FormFillTask, action_label: str) -> None:
    if task.status == "closed":
        raise FormFillError(f"填报任务已关闭，不能{action_label}")
    if task.status != "running":
        raise FormFillError(f"填报任务未进行中，不能{action_label}")


def _submission_activity_time(row: FormSubmission) -> Optional[datetime]:
    return _coerce_bjt(row.submitted_at or row.updated_at or row.created_at)


def _filter_submission_period(query, *, period_start: Optional[datetime], period_end: Optional[datetime]):
    if period_start is None or period_end is None:
        return query
    activity_time = func.coalesce(FormSubmission.submitted_at, FormSubmission.updated_at, FormSubmission.created_at)
    return query.filter(activity_time >= period_start, activity_time < period_end)


def _normalize_folder_ids(values: Iterable[Any]) -> list[int]:
    result: list[int] = []
    for value in values:
        try:
            item = int(value)
        except Exception:
            continue
        if item not in result:
            result.append(item)
    return result


def _incomplete_task_folder_ids(
    db: Session,
    task: FormFillTask,
    folder_ids: Iterable[int],
    *,
    period_start: Optional[datetime] = None,
    period_end: Optional[datetime] = None,
) -> list[int]:
    result: list[int] = []
    for folder_id in _normalize_folder_ids(folder_ids):
        query = db.query(FormSubmission.id).filter(
            FormSubmission.task_id == task.id,
            FormSubmission.folder_id == folder_id,
            FormSubmission.status.in_(FORM_FILL_COMPLETED_STATUSES),
            FormSubmission.is_deleted == 0,
        )
        query = _filter_submission_period(query, period_start=period_start, period_end=period_end)
        completed = query.first()
        if completed is None:
            result.append(folder_id)
    return result


def _has_recent_form_fill_reminder(
    db: Session,
    *,
    user_id: int,
    title: str,
    message: str,
    since: datetime,
) -> bool:
    return db.query(Notification.id).filter(
        Notification.user_id == user_id,
        Notification.title == title,
        Notification.message == message,
        Notification.related_url.like("/form-fill%"),
        Notification.created_at >= since,
    ).first() is not None


def _form_fill_reminder_recipients(
    db: Session,
    project_id: int,
    folder_ids: Iterable[int],
) -> list[UserAccount]:
    rows = db.query(UserAccount).filter(UserAccount.status == "enabled").order_by(UserAccount.id.asc()).all()
    result: list[UserAccount] = []
    seen: set[int] = set()
    for user in rows:
        if user.id is None or user.id in seen:
            continue
        if is_admin_scope(user) or any(
            has_folder_permission(
                db,
                user=user,
                project_id=project_id,
                folder_id=folder_id,
                action=action,
            )
            for folder_id in folder_ids
            for action in ("fill", "submit")
        ):
            result.append(user)
            seen.add(user.id)
    return result


def _build_form_fill_reminder_message(
    db: Session,
    task: FormFillTask,
    due_at: datetime,
    folder_ids: Iterable[int],
    reminder_type: str,
    period_label: Optional[str] = None,
) -> str:
    folder_labels = [_folder_display_name(db, task.project_id, folder_id) for folder_id in folder_ids]
    status_label = "已逾期" if reminder_type == "overdue" else "即将截止"
    folders_text = "、".join(folder_labels[:5])
    if len(folder_labels) > 5:
        folders_text += f"等 {len(folder_labels)} 个目录"
    period_text = f"当前周期 {period_label}，" if period_label and period_label != "一次性" else ""
    return (
        f"填报任务「{task.task_name}」{status_label}，{period_text}截止时间 {due_at.strftime('%Y-%m-%d %H:%M')}，"
        f"仍有 {len(folder_labels)} 个填报范围未形成已提交/已审核/已回写记录：{folders_text or '-'}。"
    )


def _form_fill_task_related_url(task: FormFillTask) -> str:
    return "/form-fill?%s" % urlencode({
        "tab": "tasks",
        "task_id": task.id,
    })


def _folder_display_name(db: Session, project_id: int, folder_id: int) -> str:
    row = db.query(ProjectFolder).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    if row is None:
        return f"#{folder_id}"
    return row.path if row.path and row.path != "/" else row.folder_name


def _coerce_bjt(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=_now_bjt().tzinfo)
    return value.astimezone(_now_bjt().tzinfo)


def _normalize_submission_statuses(values: Optional[Iterable[Any]]) -> list[str]:
    result: list[str] = []
    if values is None:
        return result
    for value in values:
        item = str(value or "").strip()
        if item and item in VALID_SUBMISSION_STATUS and item not in result:
            result.append(item)
    return result


def _generate_code(prefix: str) -> str:
    return f"{prefix}_{_now_bjt().strftime('%Y%m%d%H%M%S')}_{uuid4().hex[:6].upper()}"


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_loads(value: Optional[str], default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except Exception:
        return default
