"""Shared base for the form_fill package: errors, constants, json/code/time
helpers, permission + existence gates, visibility predicates, folder/task utils,
and fetch/assert helpers. Imports nothing from sibling submodules (layer 0)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Optional
from uuid import uuid4

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import (
    FormFillTask,
    FormSubmission,
    ProjectFolder,
    ProjectForm,
    ProjectResourceBinding,
    TableConfig,
    UserAccount,
    _now_bjt,
)
from app.services.project_context import ensure_project_root_folder
from app.services.project_permissions import (
    has_folder_permission,
    has_resource_permission,
    is_admin_scope,
    resolve_resource_actions,
)
from app.i18n import t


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


VALID_SUBMIT_MODE = {"review_writeback", "direct", "draft_only"}


DEFAULT_SUBMIT_MODE = "review_writeback"


def get_form_task(db: Session, *, user: UserAccount, task_id: int) -> FormFillTask:
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError(t("form_fill.task_not_found"), 404)
    if not _can_see_task(db, user, row):
        raise FormFillError(t("form_fill.task_view_forbidden"), 403)
    return row


def get_form_submission(db: Session, *, user: UserAccount, submission_id: int) -> FormSubmission:
    row = db.query(FormSubmission).filter(
        FormSubmission.id == submission_id,
        FormSubmission.is_deleted == 0,
    ).first()
    if row is None:
        raise FormFillError(t("form_fill.submission_not_found"), 404)
    if not _can_see_submission(db, user, row):
        raise FormFillError(t("form_fill.submission_view_forbidden"), 403)
    return row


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
        raise FormFillError(t("form_fill.submission_not_found"), 404)
    if row.submitter_user != _username(user):
        raise FormFillError(t("form_fill.submission_modify_own_only"), 403)
    return row


def _get_table_config(db: Session, table_config_id: int, project_id: int) -> TableConfig:
    row = db.query(TableConfig).filter(
        TableConfig.id == table_config_id,
        TableConfig.is_deleted == 0,
        TableConfig.status == "enabled",
    ).first()
    if row is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    if row.project_id and row.project_id != project_id:
        raise FormFillError(t("form_fill.table_not_in_project"), 400)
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
        raise FormFillError(t("form_fill.form_action_forbidden"), 403)


def _ensure_folder_action(
    db: Session,
    user: UserAccount,
    project_id: int,
    folder_id: Optional[int],
    action: str,
) -> None:
    if not has_folder_permission(db, user=user, project_id=project_id, folder_id=folder_id, action=action):
        raise FormFillError(t("form_fill.folder_action_forbidden"), 403)


def _ensure_folder_exists(db: Session, project_id: int, folder_id: Optional[int]) -> None:
    if folder_id is None:
        return
    exists = db.query(ProjectFolder.id).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    if exists is None:
        raise FormFillError(t("form_fill.folder_not_found"), 404)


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


_COMPLETED_ASSIGNEE_STATUSES = {"submitted", "approved", "written_back"}


def _get_task_for_submission(db: Session, row: FormSubmission) -> FormFillTask:
    task = db.query(FormFillTask).filter(
        FormFillTask.id == row.task_id,
        FormFillTask.is_deleted == 0,
    ).first()
    if task is None:
        raise FormFillError(t("form_fill.task_not_found"), 404)
    return task


def _ensure_task_accepts_fill(task: FormFillTask, action_label: str) -> None:
    if task.status == "closed":
        raise FormFillError(t("form_fill.task_closed_cannot", action=action_label))
    if task.status != "running":
        raise FormFillError(t("form_fill.task_not_running_cannot", action=action_label))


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
