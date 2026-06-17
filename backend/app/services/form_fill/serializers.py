"""Form/task/submission/approval -> dict serializers and period-summary helpers.
The cut point that breaks the submission<->approval reference cycle."""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import (
    FieldConfig,
    FormApprovalRecord,
    FormDesignVersion,
    FormFieldDef,
    FormFillTask,
    FormSubmission,
    FormSubmissionBatch,
    FormSubmissionRow,
    ProjectForm,
    TableConfig,
    UserAccount,
)
from app.i18n import t

from ._common import (
    FormFillError,
    _can_see_submission,
    _filter_submission_period,
    _json_loads,
    _submission_activity_time,
    _task_target_folder_ids,
    _visible_actions_for_form,
    _visible_actions_for_submission,
    _visible_actions_for_task,
)

from .periods import (
    _submission_period_info,
    _task_current_period,
    _task_period_state,
)


def _overlay_field_remarks(db: Session, form: ProjectForm, schema: dict[str, Any]) -> None:
    """P-B2: attach a per-column `remark` (口径/说明) onto each form_schema field so
    the fill grid can show it. Baseline from FieldConfig.remark (schema-mode); for
    designer-mode forms the active field defs' remark overrides (keyed by the physical
    column). Mutates `schema` in place; a no-op when nothing has a remark."""
    fields = schema.get("fields")
    if not isinstance(fields, list) or not fields:
        return
    remark_by_name: dict[str, str] = {}
    if form.table_config_id:
        for fc in db.query(FieldConfig).filter(
            FieldConfig.table_config_id == form.table_config_id, FieldConfig.is_deleted == 0
        ).all():
            if fc.remark:
                remark_by_name[fc.field_name] = fc.remark
    if form.design_mode == "designer" and form.current_version_id:
        for d in db.query(FormFieldDef).filter(
            FormFieldDef.version_id == form.current_version_id, FormFieldDef.is_deleted == 0
        ).all():
            if d.remark:
                remark_by_name[d.db_mapping_field] = d.remark
    if not remark_by_name:
        return
    for field in fields:
        if isinstance(field, dict):
            note = remark_by_name.get(field.get("field_name"))
            if note:
                field["remark"] = note


def _active_header_groups(db: Session, form: ProjectForm) -> list[dict[str, Any]]:
    """P-C2 ④: the active designer version's merged-header bands (design_json.headerGroups)."""
    if not form.current_version_id:
        return []
    version = db.query(FormDesignVersion).filter(FormDesignVersion.id == form.current_version_id).first()
    if version is None:
        return []
    design = _json_loads(version.design_json, {})
    groups = design.get("headerGroups") if isinstance(design, dict) else None
    return groups if isinstance(groups, list) else []


def form_to_item(db: Session, row: ProjectForm, *, user: UserAccount, include_schema: bool = True,
                 enrich_remark: bool = False) -> dict[str, Any]:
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
        "multi_row_enabled": int(row.multi_row_enabled or 0),
        "design_mode": row.design_mode,
        "storage_mode": getattr(row, "storage_mode", "managed") or "managed",
        "status": row.status,
        "remark": row.remark,
        "effective_actions": _visible_actions_for_form(db, user, row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if include_schema:
        schema = _json_loads(row.form_schema_json, {})
        if enrich_remark:
            _overlay_field_remarks(db, row, schema)
            item["header_groups"] = _active_header_groups(db, row)
        item["form_schema"] = schema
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
        raise FormFillError(t("form_fill.period_filter_invalid"))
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


def batch_row_to_item(row: FormSubmissionRow) -> dict[str, Any]:
    return {
        "id": row.id, "row_no": row.row_no, "row_uid": row.row_uid, "row_status": row.row_status,
        "row_pk_value": row.row_pk_value, "operation_type": row.operation_type,
        "data": _json_loads(row.data_json, {}), "diff": _json_loads(row.diff_json, None),
        "validation_result": _json_loads(row.validation_result_json, None),
        "error_message": row.error_message, "writeback_log_id": row.writeback_log_id,
    }


def batch_to_item(db: Session, batch: FormSubmissionBatch, *, user: UserAccount,
                  include_rows: bool = False) -> dict[str, Any]:
    item = {
        "id": batch.id, "batch_code": batch.batch_code, "status": batch.status,
        "partial_policy": batch.partial_policy, "form_id": batch.form_id, "task_id": batch.task_id,
        "folder_id": batch.folder_id, "form_version_id": batch.form_version_id,
        "submitter_user": batch.submitter_user,
        "row_total": batch.row_total, "row_draft": batch.row_draft, "row_submitted": batch.row_submitted,
        "row_approved": batch.row_approved, "row_written_back": batch.row_written_back,
        "row_failed": batch.row_failed,
        "writeback_batch_no": batch.writeback_batch_no, "backup_version_no": batch.backup_version_no,
        "validation_summary": _json_loads(batch.validation_summary_json, None),
        "submitted_at": batch.submitted_at.isoformat() if batch.submitted_at else None,
        "reviewed_by": batch.reviewed_by,
        "reviewed_at": batch.reviewed_at.isoformat() if batch.reviewed_at else None,
        "review_comment": batch.review_comment,
    }
    if include_rows:
        rows = db.query(FormSubmissionRow).filter(
            FormSubmissionRow.batch_id == batch.id, FormSubmissionRow.is_deleted == 0
        ).order_by(FormSubmissionRow.row_no.asc()).all()
        item["rows"] = [batch_row_to_item(r) for r in rows]
    return item


def _approval_to_item(db: Session, rec: FormApprovalRecord, *, user: UserAccount) -> dict[str, Any]:
    # target_id is scoped per approval_target (a submission id and a batch id can collide),
    # so query the right table by target.
    sub = (db.query(FormSubmission).filter(FormSubmission.id == rec.target_id).first()
           if rec.approval_target == "submission" else None)
    batch = (db.query(FormSubmissionBatch).filter(FormSubmissionBatch.id == rec.target_id).first()
             if rec.approval_target == "batch" else None)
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
        "batch": batch_to_item(db, batch, user=user) if batch else None,
    }
