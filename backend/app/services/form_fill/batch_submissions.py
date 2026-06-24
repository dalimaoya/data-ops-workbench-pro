"""P5-3 (gated, Stage C): multi-row / batch fill submission service.

Lets a filler create a batch, save multi-row drafts, validate rows, submit, and (per
submit_mode) drive batch approval + writeback via execute_batch_writeback (P5-2). Gated:
only forms with multi_row_enabled=1 use this; single-row form_submission /
execute_submission_writeback / *_fill_approval are byte-for-byte untouched.

Validation data flow (important): each row's field_key-keyed input is run through the
SAME designer validator the single-row path uses (_prepare_submission_payload). The
PREPARED physical-column data is stored in row.data_json (what execute_batch_writeback
consumes), and the validation result in row.validation_result_json. validate_batch and
submit read the STORED validation — they do NOT re-prepare from the physical data_json.

Service layer never commits; the router commits.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import (
    DatasourceConfig,
    FieldConfig,
    FormApprovalRecord,
    FormSubmissionBatch,
    FormSubmissionRow,
    ProjectForm,
    TableConfig,
    UserAccount,
)
from app.utils.crypto import decrypt_password
from app.services import approval_engine

from ._common import (
    FormFillError,
    _ensure_folder_action,
    _ensure_task_accepts_fill,
    _generate_code,
    _json_dumps,
    _json_loads,
    _now_bjt,
    _task_target_folder_ids,
    _username,
    get_form_task,
)
from .approvals import VALID_FILL_APPROVAL_ACTION, _FILL_APPROVAL_DECISION, _normalize_row_decisions
from .batch_writeback import execute_batch_writeback
from .submissions import _resolve_submit_mode
from .validation import _prepare_submission_payload

# 可编辑/可重交的批次状态。partially_returned(部分退回)也算 —— 否则填报人改不了被退回的行、
# 也没法重交,整批死锁。走与 returned 一致的恢复路径:save_batch_rows 整体重写→draft、
# submit_form_batch→submitted 重新进审批(老实例已终态,get_or_start 起新实例)。
_EDITABLE_BATCH_STATUS = {"draft", "returned", "partially_returned"}


# ── gating + loaders ──

def _load_batch_form(db: Session, *, form_id: int) -> ProjectForm:
    form = db.query(ProjectForm).filter(ProjectForm.id == form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    if int(form.multi_row_enabled or 0) != 1:
        raise FormFillError(t("form_fill.form_not_multi_row"), 400)
    return form


def _get_batch(db: Session, batch_id: int) -> FormSubmissionBatch:
    batch = db.query(FormSubmissionBatch).filter(
        FormSubmissionBatch.id == batch_id, FormSubmissionBatch.is_deleted == 0).first()
    if batch is None:
        raise FormFillError(t("form_fill.batch_not_found"), 404)
    return batch


def _get_batch_for_owner(db: Session, user: UserAccount, batch_id: int) -> FormSubmissionBatch:
    batch = _get_batch(db, batch_id)
    if batch.submitter_user != _username(user):
        raise FormFillError(t("form_fill.batch_modify_forbidden"), 403)
    return batch


def _coerce_row_op(row_pk_value: Optional[str]) -> str:
    return "update" if row_pk_value not in (None, "") else "insert"


def _batch_rows(db: Session, batch_id: int) -> list[FormSubmissionRow]:
    return db.query(FormSubmissionRow).filter(
        FormSubmissionRow.batch_id == batch_id, FormSubmissionRow.is_deleted == 0
    ).order_by(FormSubmissionRow.row_no.asc()).all()


def _row_valid(row: FormSubmissionRow) -> bool:
    return bool(_json_loads(row.validation_result_json, {"valid": True}).get("valid", True))


# ── row save (reuses the single-row designer validator per row) ──

def _save_batch_row(db: Session, *, batch: FormSubmissionBatch, row_no: int, row: dict) -> FormSubmissionRow:
    """Upsert one FormSubmissionRow (by row_uid) from a field_key-keyed payload, running it
    through the designer validator. data_json gets the PREPARED physical data; the validation
    result is stored for validate/submit to read."""
    prepared, validation, diff = _prepare_submission_payload(
        db, form_id=batch.form_id, data=row.get("data") or {},
        validation_result=row.get("validation_result"), block_invalid=False,
    )
    pk = row.get("row_pk_value") or None
    op = (row.get("operation_type") or _coerce_row_op(pk))
    row_uid = row.get("row_uid") or _generate_code("ROW")

    existing = db.query(FormSubmissionRow).filter(
        FormSubmissionRow.batch_id == batch.id, FormSubmissionRow.row_uid == row_uid,
        FormSubmissionRow.is_deleted == 0).first()
    target = existing or FormSubmissionRow(
        project_id=batch.project_id, batch_id=batch.id, folder_id=batch.folder_id, row_uid=row_uid)
    target.row_no = row_no
    target.row_pk_value = pk
    target.operation_type = op
    target.data_json = _json_dumps(prepared)
    target.diff_json = _json_dumps(diff)
    target.validation_result_json = _json_dumps(validation)
    target.row_status = "draft"
    target.error_message = None
    if existing is None:
        db.add(target)
    db.flush()
    return target


def _refresh_row_counts(db: Session, batch: FormSubmissionBatch) -> None:
    rows = _batch_rows(db, batch.id)
    batch.row_total = len(rows)
    batch.row_draft = sum(1 for r in rows if r.row_status == "draft")
    batch.row_submitted = sum(1 for r in rows if r.row_status == "submitted")
    batch.row_approved = sum(1 for r in rows if r.row_status == "approved")


# ── batch approval helpers (batch-only; never touch the submission approval queries) ──

def _pending_batch_approval(db: Session, batch: FormSubmissionBatch) -> Optional[FormApprovalRecord]:
    return db.query(FormApprovalRecord).filter(
        FormApprovalRecord.approval_target == "batch",
        FormApprovalRecord.target_id == batch.id,
        FormApprovalRecord.status == "pending",
        FormApprovalRecord.is_deleted == 0,
    ).first()


def _open_batch_approval(db: Session, batch: FormSubmissionBatch, *, requested_by: str,
                         approval_type: str = "fill_writeback") -> FormApprovalRecord:
    existing = _pending_batch_approval(db, batch)
    if existing is not None:
        return existing
    rec = FormApprovalRecord(
        approval_code=_generate_code("FAP"), project_id=batch.project_id,
        folder_id=batch.folder_id, task_id=batch.task_id, form_id=batch.form_id,
        approval_target="batch", target_id=batch.id, approval_type=approval_type,
        status="pending", requested_by=requested_by, created_by=requested_by, updated_by=requested_by,
    )
    db.add(rec)
    db.flush()
    # 提交时即起审批引擎实例(若无),让"我的待办"从提交起就能看到待审节点
    approval_engine.get_or_start_instance(
        db, biz_type=approval_type, target_type="batch", target_id=batch.id,
        project_id=batch.project_id, initiator=batch.submitter_user,
        scope_form_id=batch.form_id, scope_dept_id=batch.folder_id)
    return rec


def _withdraw_batch_approval(db: Session, batch: FormSubmissionBatch) -> None:
    rec = _pending_batch_approval(db, batch)
    if rec is not None:
        rec.is_deleted = 1
        db.flush()


def _assemble_batch_writeback_ctx(db: Session, *, batch: FormSubmissionBatch) -> tuple[list[FormSubmissionRow], dict]:
    """Load everything execute_batch_writeback needs (re-checks the multi_row gate)."""
    form = _load_batch_form(db, form_id=batch.form_id)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id, TableConfig.is_deleted == 0).first()
    if table_config is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.status == "enabled", DatasourceConfig.is_deleted == 0).first()
    if datasource is None:
        raise FormFillError(t("form_fill.datasource_not_found_or_disabled"), 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id, FieldConfig.is_deleted == 0
    ).order_by(FieldConfig.field_order_no.asc()).all()
    schema = _json_loads(form.form_schema_json, {})
    rows = _batch_rows(db, batch.id)
    ctx = {
        "form": form, "table_config": table_config, "datasource": datasource,
        "datasource_password": decrypt_password(datasource.password_encrypted),
        "fields": fields, "schema": schema,
    }
    return rows, ctx


def _auto_approve_for_batch(db: Session, *, user: UserAccount, batch: FormSubmissionBatch) -> None:
    """direct submit_mode: auto-approve (audited) then run execute_batch_writeback inline."""
    _ensure_folder_action(db, user, batch.project_id, batch.folder_id, "writeback")  # fail-fast
    operator = _username(user)
    rec = FormApprovalRecord(
        approval_code=_generate_code("FAP"), project_id=batch.project_id, folder_id=batch.folder_id,
        task_id=batch.task_id, form_id=batch.form_id, approval_target="batch", target_id=batch.id,
        approval_type="fill_writeback", status="approved", requested_by=operator, approver_user=operator,
        approve_time=_now_bjt(), decision_comment="direct 模式自动通过(批次)",
        created_by=operator, updated_by=operator,
    )
    db.add(rec)
    batch.status = "approved"
    batch.reviewed_by = operator
    batch.reviewed_at = _now_bjt()
    for row in _batch_rows(db, batch.id):
        row.row_status = "approved"
    _refresh_row_counts(db, batch)
    db.flush()
    rows, ctx = _assemble_batch_writeback_ctx(db, batch=batch)
    execute_batch_writeback(db, batch=batch, rows=rows, operator_user=operator, **ctx)


# ── public service (router commits) ──

def create_form_batch(db: Session, *, user: UserAccount, form_id: int, folder_id: Optional[int],
                      rows: list[dict], partial_policy: str = "all_or_nothing",
                      task_id: Optional[int] = None, submit: bool = False) -> FormSubmissionBatch:
    form = _load_batch_form(db, form_id=form_id)
    if task_id:
        task = get_form_task(db, user=user, task_id=task_id)
        _ensure_task_accepts_fill(task, "新增批量提交")
        if folder_id not in _task_target_folder_ids(task):
            raise FormFillError(t("form_fill.task_folder_out_of_scope"), 403)
    _ensure_folder_action(db, user, form.project_id, folder_id, "fill")
    policy = partial_policy if partial_policy in ("all_or_nothing", "allow_partial") else "all_or_nothing"
    batch = FormSubmissionBatch(
        project_id=form.project_id, folder_id=folder_id, task_id=task_id, form_id=form.id,
        form_version_id=form.current_version_id, batch_code=_generate_code("FFB"),
        submitter_user=_username(user), status="draft", partial_policy=policy,
        created_by=_username(user), updated_by=_username(user),
    )
    db.add(batch)
    db.flush()
    for idx, row in enumerate(rows or [], start=1):
        _save_batch_row(db, batch=batch, row_no=idx, row=row)
    _refresh_row_counts(db, batch)
    if submit:
        return submit_form_batch(db, user=user, batch_id=batch.id)
    return batch


def save_batch_rows(db: Session, *, user: UserAccount, batch_id: int, rows: list[dict],
                    partial_policy: Optional[str] = None) -> FormSubmissionBatch:
    batch = _get_batch_for_owner(db, user, batch_id)
    if batch.status not in _EDITABLE_BATCH_STATUS:
        raise FormFillError(t("form_fill.batch_modify_not_allowed"), 400)
    form = _load_batch_form(db, form_id=batch.form_id)
    if batch.task_id:
        task = get_form_task(db, user=user, task_id=batch.task_id)
        _ensure_task_accepts_fill(task, "保存批量草稿")
    _ensure_folder_action(db, user, form.project_id, batch.folder_id, "fill")
    if partial_policy in ("all_or_nothing", "allow_partial"):
        batch.partial_policy = partial_policy
    # full rewrite: upsert provided rows by row_uid, soft-delete the rest
    kept_uids = set()
    for idx, row in enumerate(rows or [], start=1):
        saved = _save_batch_row(db, batch=batch, row_no=idx, row=row)
        kept_uids.add(saved.row_uid)
    for existing in _batch_rows(db, batch.id):
        if existing.row_uid not in kept_uids:
            existing.is_deleted = 1
    db.flush()
    batch.status = "draft"
    _refresh_row_counts(db, batch)
    _withdraw_batch_approval(db, batch)  # editing a returned batch frees the pending slot
    db.flush()
    return batch


def validate_batch(db: Session, *, user: UserAccount, batch_id: int) -> dict:
    batch = _get_batch(db, batch_id)
    _ensure_folder_action(db, user, batch.project_id, batch.folder_id, "view")
    rows = _batch_rows(db, batch.id)
    row_reports = []
    invalid = 0
    for r in rows:
        validation = _json_loads(r.validation_result_json, {"valid": True})
        ok = bool(validation.get("valid", True))
        if not ok:
            invalid += 1
        # Normalize a `field` key onto each error so the grid can highlight the
        # offending cell regardless of validation mode: schema-mode errors key by
        # `field_name`, designer-mode by `field_key` (both equal the grid column).
        # Cross-field/form-level rules have no field -> field stays None (the grid
        # falls back to highlighting the whole row).
        errors = []
        for e in (validation.get("errors") or []):
            if isinstance(e, dict):
                errors.append({**e, "field": e.get("field_name") or e.get("field_key")})
            else:
                errors.append({"message": str(e), "field": None})
        row_reports.append({"row_no": r.row_no, "row_uid": r.row_uid, "valid": ok,
                            "errors": errors})
    summary = {"total": len(rows), "invalid": invalid, "valid": invalid == 0}
    batch.validation_summary_json = _json_dumps(summary)
    db.flush()
    return {**summary, "rows": row_reports}


def submit_form_batch(db: Session, *, user: UserAccount, batch_id: int) -> FormSubmissionBatch:
    batch = _get_batch_for_owner(db, user, batch_id)
    if batch.status not in _EDITABLE_BATCH_STATUS:
        raise FormFillError(t("form_fill.batch_submit_not_allowed"), 400)
    form = _load_batch_form(db, form_id=batch.form_id)
    if batch.task_id:
        task = get_form_task(db, user=user, task_id=batch.task_id)
        _ensure_task_accepts_fill(task, "提交批量填报")
    submit_mode = _resolve_submit_mode(db, form_id=batch.form_id)
    if submit_mode == "draft_only":
        raise FormFillError(t("form_fill.form_draft_only_no_submit"), 400)
    _ensure_folder_action(db, user, form.project_id, batch.folder_id, "submit")
    rows = _batch_rows(db, batch.id)
    if not rows:
        raise FormFillError(t("form_fill.batch_no_rows"), 400)
    invalid = [r for r in rows if not _row_valid(r)]
    if invalid:
        first = _json_loads(invalid[0].validation_result_json, {}).get("errors") or []
        msg = first[0].get("message") if first else "请检查必填项和字段格式"
        raise FormFillError(t("form_fill.submission_validation_failed", error=msg), 400)
    for r in rows:
        r.row_status = "submitted"
    batch.form_version_id = form.current_version_id  # lock the design version at submit
    batch.status = "submitted"
    batch.submitted_at = _now_bjt()
    _refresh_row_counts(db, batch)
    if submit_mode == "direct":
        _auto_approve_for_batch(db, user=user, batch=batch)
    else:  # review_writeback
        _open_batch_approval(db, batch, requested_by=batch.submitter_user)
    db.flush()
    return batch


def decide_batch_approval(db: Session, *, user: UserAccount, batch_id: int, action: str,
                          comment: Optional[str] = None, row_decisions=None) -> FormSubmissionBatch:
    batch = _get_batch(db, batch_id)
    if batch.status != "submitted":
        raise FormFillError(t("form_fill.approval_only_submitted"))
    if action not in VALID_FILL_APPROVAL_ACTION:
        raise FormFillError(t("form_fill.approval_action_invalid"))
    operator = _username(user)
    rec = _pending_batch_approval(db, batch) or _open_batch_approval(db, batch, requested_by=batch.submitter_user)
    # 收编进同一审批引擎(target_type='batch')。默认单节点流 = 行为不变;多节点中间 approve 不写镜像。
    instance = approval_engine.get_or_start_instance(
        db, biz_type=rec.approval_type, target_type="batch", target_id=batch.id,
        project_id=batch.project_id, initiator=batch.submitter_user,
        scope_form_id=batch.form_id, scope_dept_id=batch.folder_id,
    )
    # 鉴权:先定位 actor 所在分支节点;配置具名节点用身份、默认/folder 节点用 folder 门。
    _task, _node = approval_engine.locate_actor_node(db, instance=instance, user=user)
    if not approval_engine.actor_authorized(db, instance=instance, user=user, node=_node):
        raise FormFillError(t("form_fill.approval_node_forbidden"), 403)
    if approval_engine.is_default_gate_node(instance, node=_node):
        _ensure_folder_action(db, user, batch.project_id, batch.folder_id, "approve")
    result = approval_engine.advance(db, instance=instance, action=action, user=user, comment=comment)
    if not result.terminal:
        rec.updated_by = operator
        rec.updated_at = _now_bjt()
        db.flush()
        return batch
    rec_status, _sub_status, _assignee_status, _audit_stage = _FILL_APPROVAL_DECISION[result.decision]
    rec.status = rec_status
    rec.approver_user = operator
    rec.approve_time = _now_bjt()
    rec.decision_comment = comment
    rec.updated_by = operator
    normalized = _normalize_row_decisions(row_decisions) if action in {"return", "reject"} else None
    if normalized is not None:
        rec.row_decisions_json = _json_dumps(normalized)
    if action == "approve":
        batch.status = "approved"
        for r in _batch_rows(db, batch.id):
            r.row_status = "approved"
    else:  # return / reject
        returned_uids = {e["row_key"] for e in (normalized or {}).get("rows", [])} if normalized else set()
        rows = _batch_rows(db, batch.id)
        if returned_uids:  # partial return: only named rows go back
            for r in rows:
                if r.row_uid in returned_uids:
                    r.row_status = "returned"
            batch.status = "partially_returned"
        else:
            for r in rows:
                r.row_status = "returned"
            batch.status = "returned"
    batch.reviewed_by = operator
    batch.reviewed_at = _now_bjt()
    batch.review_comment = comment
    _refresh_row_counts(db, batch)
    db.flush()
    return batch


def execute_form_batch_writeback(db: Session, *, user: UserAccount, batch_id: int) -> FormSubmissionBatch:
    batch = _get_batch(db, batch_id)
    if batch.status != "approved":
        raise FormFillError(t("form_fill.batch_writeback_only_approved"), 400)
    rows, ctx = _assemble_batch_writeback_ctx(db, batch=batch)
    return execute_batch_writeback(db, batch=batch, rows=rows, operator_user=_username(user), **ctx)


def list_form_batches(db: Session, *, user: UserAccount, form_id: int, status: Optional[str] = None,
                      task_id: Optional[int] = None, mine: bool = False) -> list[FormSubmissionBatch]:
    form = _load_batch_form(db, form_id=form_id)
    q = db.query(FormSubmissionBatch).filter(
        FormSubmissionBatch.form_id == form.id, FormSubmissionBatch.is_deleted == 0)
    if status:
        q = q.filter(FormSubmissionBatch.status == status)
    if task_id:
        q = q.filter(FormSubmissionBatch.task_id == task_id)
    if mine:
        q = q.filter(FormSubmissionBatch.submitter_user == _username(user))
    return q.order_by(FormSubmissionBatch.id.desc()).all()


def get_form_batch(db: Session, *, user: UserAccount, batch_id: int) -> tuple[FormSubmissionBatch, list[FormSubmissionRow]]:
    batch = _get_batch(db, batch_id)
    _ensure_folder_action(db, user, batch.project_id, batch.folder_id, "view")
    return batch, _batch_rows(db, batch.id)
