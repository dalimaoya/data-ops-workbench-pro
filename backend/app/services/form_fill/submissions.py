"""Form/task/submission CRUD — the top business layer (no sibling imports it)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

import uuid

from app.models import (
    DatasourceConfig,
    FieldConfig,
    FormFillTask,
    FormSubmission,
    ProjectForm,
    UserAccount,
    _now_bjt,
)
from app.services.project_context import resolve_folder_id, resolve_project_id
from app.services.project_permissions import (
    has_resource_permission,
    is_admin_scope,
)
from app.i18n import t

from .collection_table import create_collection_table

from ._common import (
    DEFAULT_SUBMIT_MODE,
    FormFillError,
    VALID_FORM_STATUS,
    VALID_SUBMIT_MODE,
    VALID_TASK_STATUS,
    _can_see_form,
    _can_see_form_via_assigned_task,
    _can_see_submission,
    _can_see_task,
    _ensure_folder_action,
    _ensure_folder_exists,
    _ensure_form_action,
    _ensure_task_accepts_fill,
    _generate_code,
    _get_submission_for_owner,
    _get_table_config,
    _get_task_for_submission,
    _json_dumps,
    _json_loads,
    _normalize_folder_ids,
    _normalize_submission_statuses,
    _resolve_form_folder_id,
    _task_target_folder_ids,
    _upsert_resource_binding,
    _username,
    get_form_submission,
    get_form_task,
)

from .validation import _prepare_submission_payload

from .periods import (
    _close_open_periods,
    _normalize_cycle,
    _sync_assignee_on_submission,
    open_period,
)

from .serializers import (
    _build_submission_period_summary,
    _filter_submission_items_by_period,
    _normalize_period_scope,
    form_to_item,
    submission_to_item,
    task_to_item,
)

from .approvals import (
    _apply_submit_mode_post_actions,
    _withdraw_pending_approval,
)


def _resolve_submit_mode(db: Session, *, form_id: int) -> str:
    """The form's submit_mode, normalized; unknown/dirty values fall back to review_writeback."""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    mode = (form.submit_mode or DEFAULT_SUBMIT_MODE).strip().lower()
    return mode if mode in VALID_SUBMIT_MODE else DEFAULT_SUBMIT_MODE


def update_form_submit_mode(db: Session, *, user: UserAccount, form_id: int, submit_mode: str) -> ProjectForm:
    """Change a form's submit_mode (manage_form gated). In-progress drafts use the new mode next submit."""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    _ensure_folder_action(db, user, form.project_id, form.folder_id, "manage_form")
    mode = (submit_mode or "").strip().lower()
    if mode not in VALID_SUBMIT_MODE:
        raise FormFillError(t("form_fill.submit_mode_invalid"))
    form.submit_mode = mode
    form.updated_by = _username(user)
    form.updated_at = _now_bjt()
    db.flush()
    return form


def archive_project_form(db: Session, *, user: UserAccount, form_id: int, archived: bool) -> ProjectForm:
    """停用/恢复表单(manage_form gated)。停用 = status='archived':从填报入口隐藏、数据保留、可恢复。"""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    _ensure_folder_action(db, user, form.project_id, form.folder_id, "manage_form")
    form.status = "archived" if archived else "draft"
    form.updated_by = _username(user)
    form.updated_at = _now_bjt()
    db.flush()
    return form


def delete_project_form(db: Session, *, user: UserAccount, form_id: int) -> dict:
    """删除表单(manage_form gated,带护栏)。仅当 0 提交时允许硬删(软删 is_deleted=1);
    已有提交则拒绝并提示改用停用,避免扯断提交/批次/回写的审计链。"""
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    _ensure_folder_action(db, user, form.project_id, form.folder_id, "manage_form")
    sub_count = db.query(FormSubmission).filter(
        FormSubmission.form_id == form_id, FormSubmission.is_deleted == 0,
    ).count()
    if sub_count > 0:
        raise FormFillError(f"该表单已有 {sub_count} 条提交,请改用「停用」(从填报入口隐藏、数据与审计留痕保留)", 400)
    form.is_deleted = 1
    form.updated_by = _username(user)
    form.updated_at = _now_bjt()
    db.flush()
    return {"deleted": True, "form_name": form.form_name}


def _resolve_collection_datasource(db: Session, storage_mode: str, datasource_id: Optional[int]) -> DatasourceConfig:
    """Resolve the datasource a collect/create form materialises its 采集表 in.
    collect -> the admin-designated 采集库; create -> the caller-chosen datasource."""
    if storage_mode == "collect":
        ds = db.query(DatasourceConfig).filter(
            DatasourceConfig.is_collection_store == 1,
            DatasourceConfig.status == "enabled",
            DatasourceConfig.is_deleted == 0,
        ).order_by(DatasourceConfig.id.asc()).first()
        if ds is None:
            raise FormFillError(t("form_fill.no_collection_store"), 400)
        return ds
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == datasource_id,
        DatasourceConfig.status == "enabled",
        DatasourceConfig.is_deleted == 0,
    ).first()
    if ds is None:
        raise FormFillError(t("form_fill.datasource_not_found_or_disabled"), 404)
    return ds


def create_project_form(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    folder_id: Optional[int],
    table_config_id: Optional[int] = None,
    form_name: str,
    form_type: str = "single_table",
    form_schema: Optional[dict[str, Any]] = None,
    submit_mode: str = "review_writeback",
    status: str = "draft",
    remark: Optional[str] = None,
    storage_mode: str = "managed",
    collection: Optional[dict[str, Any]] = None,
    multi_row_enabled: bool = False,
) -> ProjectForm:
    resolved_project_id = resolve_project_id(db, project_id)
    storage_mode = (storage_mode or "managed").strip().lower()
    if storage_mode not in ("managed", "collect", "create"):
        raise FormFillError(t("form_fill.invalid_storage_mode", mode=storage_mode), 400)

    if storage_mode in ("collect", "create"):
        # Materialising a physical table is DDL — admin-only, regardless of folder grants.
        if not is_admin_scope(user):
            raise FormFillError(t("form_fill.collection_create_admin_only"), 403)
        resolved_folder_id = resolve_folder_id(db, resolved_project_id, folder_id)
        _ensure_folder_action(db, user, resolved_project_id, resolved_folder_id, "manage_form")
        spec = collection or {}
        datasource = _resolve_collection_datasource(db, storage_mode, spec.get("datasource_id"))
        table_name = (spec.get("table_name") or "").strip() or f"fb_collect_{uuid.uuid4().hex[:12]}"
        table_config = create_collection_table(
            db,
            datasource=datasource,
            user=user,
            table_name=table_name,
            table_alias=spec.get("table_alias") or form_name.strip(),
            table_comment=spec.get("table_comment"),
            fields=spec.get("fields") or [],
            project_id=resolved_project_id,
            folder_id=resolved_folder_id,
            origin="collection" if storage_mode == "collect" else "created",
        )
    else:
        if not table_config_id:
            raise FormFillError(t("form_fill.table_config_required"), 400)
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
            raise FormFillError(t("form_fill.form_create_forbidden"), 403)

    if status not in VALID_FORM_STATUS:
        raise FormFillError(t("form_fill.form_status_invalid"))
    normalized_submit_mode = (submit_mode or DEFAULT_SUBMIT_MODE).strip().lower()
    if normalized_submit_mode not in VALID_SUBMIT_MODE:
        raise FormFillError(t("form_fill.submit_mode_invalid"))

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
        storage_mode=storage_mode,
        multi_row_enabled=1 if multi_row_enabled else 0,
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
        raise FormFillError(t("form_fill.form_not_found"), 404)
    if not (_can_see_form(db, user, row) or _can_see_form_via_assigned_task(db, user, row)):
        raise FormFillError(t("form_fill.form_view_forbidden"), 403)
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
        raise FormFillError(t("form_fill.task_status_invalid"))

    target_ids = _normalize_folder_ids(list(target_folder_ids))
    if not target_ids:
        if form.folder_id is None:
            raise FormFillError(t("form_fill.task_need_folder"))
        target_ids = [form.folder_id]
    for folder_id in target_ids:
        _ensure_folder_exists(db, form.project_id, folder_id)
        _ensure_folder_action(db, user, form.project_id, folder_id, "manage_form")

    # 周期任务(daily/weekly/monthly)自动开启持久化周期实例(冻结分母 + assignee 快照);
    # 一次性任务保持 legacy(auto_period=0,行为不变)。
    auto_period = 1 if _normalize_cycle(cycle_type) != "once" else 0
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
        auto_period=auto_period,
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
    # 直接以 running 建的周期任务,立即开当期(否则要等 status 切换才开)。
    if row.status == "running" and row.auto_period == 1:
        open_period(db, row, operator=_username(user))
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


def update_form_task_status(
    db: Session,
    *,
    user: UserAccount,
    task_id: int,
    status: str,
) -> FormFillTask:
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError(t("form_fill.task_not_found"), 404)
    next_status = (status or "").strip().lower()
    if next_status not in {"running", "closed"}:
        raise FormFillError(t("form_fill.task_status_transition_invalid"))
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


def update_form_task(
    db: Session,
    *,
    user: UserAccount,
    task_id: int,
    task_name: str,
    target_folder_ids: Iterable[int],
    cycle_type: str = "once",
    due_at: Optional[datetime] = None,
    submit_policy: str = "per_folder",
    remark: Optional[str] = None,
) -> FormFillTask:
    """Edit an existing task (name / cycle / due / target departments / policy / remark).
    Authorizes manage_form on BOTH the current targets (must own the task as it stands) and the
    new targets (can't push to a department you don't manage). PUT semantics = replace editables."""
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError(t("form_fill.task_not_found"), 404)
    for folder_id in _task_target_folder_ids(row):
        _ensure_folder_action(db, user, row.project_id, folder_id, "manage_form")

    new_ids = _normalize_folder_ids(list(target_folder_ids))
    if not new_ids:
        raise FormFillError(t("form_fill.task_need_folder"))
    for folder_id in new_ids:
        _ensure_folder_exists(db, row.project_id, folder_id)
        _ensure_folder_action(db, user, row.project_id, folder_id, "manage_form")

    row.task_name = task_name.strip()
    row.target_folder_ids_json = _json_dumps(new_ids)
    row.cycle_type = cycle_type or "once"
    row.due_at = due_at
    row.submit_policy = submit_policy or "per_folder"
    row.remark = remark
    # 周期改了 → auto_period 跟着切:转周期则(running 时)开当期;转一次性则关掉在跑周期。
    new_auto = 1 if _normalize_cycle(cycle_type) != "once" else 0
    if new_auto != row.auto_period:
        row.auto_period = new_auto
        if new_auto == 1 and row.status == "running":
            open_period(db, row, operator=_username(user))
        elif new_auto == 0:
            _close_open_periods(db, row, operator=_username(user))
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    _upsert_resource_binding(
        db,
        project_id=row.project_id,
        folder_id=None,
        resource_type="form_task",
        resource_id=row.id,
        display_name=row.task_name,
        operator=_username(user),
    )
    db.flush()
    return row


def delete_form_task(db: Session, *, user: UserAccount, task_id: int) -> FormFillTask:
    """Soft-delete a task. Requires manage_form on its target departments. Submissions already
    filed against it are real data and are left intact (only the task disappears from the list)."""
    row = db.query(FormFillTask).filter(FormFillTask.id == task_id, FormFillTask.is_deleted == 0).first()
    if row is None:
        raise FormFillError(t("form_fill.task_not_found"), 404)
    for folder_id in _task_target_folder_ids(row):
        _ensure_folder_action(db, user, row.project_id, folder_id, "manage_form")
    row.is_deleted = 1
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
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
        raise FormFillError(t("form_fill.form_draft_only_no_submit"))
    target_ids = _task_target_folder_ids(task)
    if folder_id not in target_ids:
        raise FormFillError(t("form_fill.task_folder_out_of_scope"), 403)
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
    include_data: bool = False,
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
    items = [submission_to_item(row, db=db, user=user, include_data=include_data) for row in visible]
    period_summary = _build_submission_period_summary(items)
    filtered_items = _filter_submission_items_by_period(
        items,
        period_scope=normalized_period_scope,
        period_key=normalized_period_key,
    )
    return {"total": len(filtered_items), "items": filtered_items, "period_summary": period_summary}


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
        raise FormFillError(t("form_fill.submission_modify_not_allowed"))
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
        raise FormFillError(t("form_fill.submission_submit_not_allowed"))
    task = _get_task_for_submission(db, row)
    _ensure_task_accepts_fill(task, "提交数据")
    submit_mode_value = _resolve_submit_mode(db, form_id=row.form_id)
    if submit_mode_value == "draft_only":
        raise FormFillError(t("form_fill.form_draft_only_no_submit"))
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
        raise FormFillError(t("form_fill.task_not_found"), 404)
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
