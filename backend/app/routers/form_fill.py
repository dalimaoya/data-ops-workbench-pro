"""Project form-fill APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FormSubmission, FormSubmissionBatch, UserAccount
from app.services.form_fill import (
    FormFillError,
    batch_to_item,
    copy_form_submission_as_draft,
    create_form_batch,
    create_form_submission,
    create_form_task,
    create_project_form,
    decide_batch_approval,
    execute_form_batch_writeback,
    execute_submission_writeback,
    undo_submission_writeback,
    form_to_item,
    get_form_batch,
    list_form_batches,
    save_batch_rows,
    submit_form_batch,
    validate_batch,
    generate_submission_writeback_preview,
    get_form_submission,
    get_form_task,
    get_project_form,
    list_form_submissions,
    list_form_tasks,
    list_project_forms,
    prepare_submission_writeback_backup,
    review_form_submission,
    submission_to_item,
    submit_form_submission,
    task_to_item,
    update_form_submission,
    update_form_submit_mode,
    archive_project_form,
    delete_project_form,
    update_form_task_status,
    update_form_task,
    delete_form_task,
    roll_auto_periods,
    roll_periods,
)
from app.services.project_context import resolve_project_id
from app.utils.audit import log_operation
from app.utils.auth import get_current_user
from app.i18n import t


router = APIRouter(prefix="/api/form-fill", tags=["填报管理"])


class CollectionFieldInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    type: str = "string"
    required: bool = False
    max_length: Optional[int] = None
    label: Optional[str] = None
    comment: Optional[str] = None


class CollectionSpec(BaseModel):
    # for storage_mode='create' the admin picks a datasource; 'collect' uses the
    # designated 采集库, so datasource_id is ignored there.
    datasource_id: Optional[int] = None
    table_name: Optional[str] = None  # auto-generated fb_collect_* if omitted
    table_alias: Optional[str] = None
    table_comment: Optional[str] = None
    fields: list[CollectionFieldInput] = Field(default_factory=list)


class ProjectFormCreateRequest(BaseModel):
    project_id: Optional[int] = None
    folder_id: Optional[int] = None
    # required only for storage_mode='managed' (relate to an existing managed table);
    # for collect/create the table is created+onboarded and table_config_id is derived.
    table_config_id: Optional[int] = None
    storage_mode: str = "managed"  # managed | collect | create
    collection: Optional[CollectionSpec] = None
    form_name: str = Field(..., min_length=1, max_length=128)
    form_type: str = "single_table"
    form_schema: Optional[dict[str, Any]] = None
    submit_mode: str = "review_writeback"
    status: str = "draft"
    remark: Optional[str] = None
    multi_row_enabled: bool = False


class FormTaskCreateRequest(BaseModel):
    form_id: int
    task_name: str = Field(..., min_length=1, max_length=128)
    target_folder_ids: list[int] = Field(default_factory=list)
    cycle_type: str = "once"
    due_at: Optional[datetime] = None
    status: str = "draft"
    submit_policy: str = "per_folder"
    remark: Optional[str] = None


class FormTaskStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(running|closed)$")


class FormTaskUpdateRequest(BaseModel):
    task_name: str = Field(..., min_length=1, max_length=128)
    target_folder_ids: list[int] = Field(default_factory=list)
    cycle_type: str = "once"
    due_at: Optional[datetime] = None
    submit_policy: str = "per_folder"
    remark: Optional[str] = None


class SubmissionCreateRequest(BaseModel):
    folder_id: int
    data: dict[str, Any] = Field(default_factory=dict)
    submit: bool = False
    validation_result: Optional[dict[str, Any]] = None


class SubmissionUpdateRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    validation_result: Optional[dict[str, Any]] = None


class SubmissionReviewRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|return)$")
    comment: Optional[str] = None


class SubmissionWritebackExecuteRequest(BaseModel):
    confirm: bool = False


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


def _raise_form_error(exc: FormFillError) -> None:
    raise HTTPException(exc.status_code, str(exc))


def _log_failed_submission_action(
    db: Session,
    *,
    submission_id: int,
    operation_type: str,
    exc: FormFillError,
    user: UserAccount,
) -> None:
    """Persist a failure audit even when the business transaction is rolled back."""
    try:
        db.rollback()
        submission = db.query(FormSubmission).filter(FormSubmission.id == submission_id).first()
        log_operation(
            db,
            "填报管理",
            operation_type,
            "failed",
            target_id=submission_id,
            target_code=submission.submission_code if submission else None,
            target_name=submission.submitter_user if submission else None,
            message=f"{operation_type}失败：{str(exc)}",
            operator=_username(user),
            project_id=submission.project_id if submission else None,
        )
        db.commit()
    except Exception:
        db.rollback()


@router.get("/forms")
def api_list_project_forms(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    keyword: Optional[str] = None,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_project_forms(
            db,
            user=user,
            project_id=project_id,
            folder_id=folder_id,
            keyword=keyword,
            status=status,
        )
    except FormFillError as exc:
        _raise_form_error(exc)


@router.post("/forms")
def api_create_project_form(
    body: ProjectFormCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = create_project_form(
            db,
            user=user,
            project_id=body.project_id,
            folder_id=body.folder_id,
            table_config_id=body.table_config_id,
            form_name=body.form_name,
            form_type=body.form_type,
            form_schema=body.form_schema,
            submit_mode=body.submit_mode,
            status=body.status,
            remark=body.remark,
            storage_mode=body.storage_mode,
            collection=body.collection.model_dump() if body.collection else None,
            multi_row_enabled=body.multi_row_enabled,
        )
        log_operation(
            db,
            "填报管理",
            "创建填报表单",
            "success",
            target_id=row.id,
            target_code=row.form_code,
            target_name=row.form_name,
            message=f"创建填报表单：{row.form_name}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return form_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/forms/{form_id}")
def api_get_project_form(
    form_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = get_project_form(db, user=user, form_id=form_id)
        return form_to_item(db, row, user=user, enrich_remark=True)
    except FormFillError as exc:
        _raise_form_error(exc)


class SubmitModeRequest(BaseModel):
    submit_mode: str


@router.put("/forms/{form_id}/submit-mode")
def api_update_form_submit_mode(
    form_id: int,
    body: SubmitModeRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = update_form_submit_mode(db, user=user, form_id=form_id, submit_mode=body.submit_mode)
        log_operation(
            db, "填报管理", "修改提交模式", "success", target_id=row.id, target_code=row.form_code,
            target_name=row.form_name, message=f"提交模式改为 {row.submit_mode}",
            operator=_username(user), project_id=row.project_id,
        )
        db.commit()
        return form_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


class ArchiveRequest(BaseModel):
    archived: bool = True


@router.put("/forms/{form_id}/archive")
def api_archive_form(
    form_id: int,
    body: ArchiveRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """停用/恢复表单(软删,数据保留)。"""
    try:
        row = archive_project_form(db, user=user, form_id=form_id, archived=body.archived)
        log_operation(
            db, "填报管理", "停用表单" if body.archived else "恢复表单", "success",
            target_id=row.id, target_code=row.form_code, target_name=row.form_name,
            message=("停用" if body.archived else "恢复") + f"表单 {row.form_name}",
            operator=_username(user), project_id=row.project_id,
        )
        db.commit()
        return form_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.delete("/forms/{form_id}")
def api_delete_form(
    form_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """删除表单(仅 0 提交时硬删,否则拒绝并提示改用停用)。"""
    try:
        res = delete_project_form(db, user=user, form_id=form_id)
        log_operation(
            db, "填报管理", "删除表单", "success",
            target_id=form_id, target_name=res.get("form_name"),
            message=f"删除表单 {res.get('form_name')}", operator=_username(user),
        )
        db.commit()
        return res
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/tasks")
def api_list_form_tasks(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        # 无调度器:列表读取即"心跳",懒滚动本项目所有 running 周期任务(关过期期/开当期/标逾期,
        # 幂等、按任务隔离错误)。一次性/legacy 任务为 no-op。
        pid = resolve_project_id(db, project_id)
        roll_auto_periods(db, project_id=pid, operator="auto")
        db.commit()
        return list_form_tasks(
            db,
            user=user,
            project_id=pid,
            folder_id=folder_id,
            status=status,
        )
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/tasks")
def api_create_form_task(
    body: FormTaskCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = create_form_task(
            db,
            user=user,
            form_id=body.form_id,
            task_name=body.task_name,
            target_folder_ids=body.target_folder_ids,
            cycle_type=body.cycle_type,
            due_at=body.due_at,
            status=body.status,
            submit_policy=body.submit_policy,
            remark=body.remark,
        )
        log_operation(
            db,
            "填报管理",
            "创建填报任务",
            "success",
            target_id=row.id,
            target_code=row.task_code,
            target_name=row.task_name,
            message=f"创建填报任务：{row.task_name}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return task_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/tasks/{task_id}")
def api_get_form_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = get_form_task(db, user=user, task_id=task_id)
        if row.auto_period == 1 and row.status == "running":  # 懒滚动这条任务的周期
            roll_periods(db, row, operator="auto")
            db.commit()
        return task_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/tasks/{task_id}/status")
def api_update_form_task_status(
    task_id: int,
    body: FormTaskStatusRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = update_form_task_status(
            db,
            user=user,
            task_id=task_id,
            status=body.status,
        )
        is_close = row.status == "closed"
        log_operation(
            db,
            "填报管理",
            "关闭填报任务" if is_close else "重开填报任务",
            "success",
            target_id=row.id,
            target_code=row.task_code,
            target_name=row.task_name,
            message=f"{'关闭' if is_close else '重开'}填报任务：{row.task_name}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return task_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.put("/tasks/{task_id}")
def api_update_form_task(
    task_id: int,
    body: FormTaskUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = update_form_task(
            db,
            user=user,
            task_id=task_id,
            task_name=body.task_name,
            target_folder_ids=body.target_folder_ids,
            cycle_type=body.cycle_type,
            due_at=body.due_at,
            submit_policy=body.submit_policy,
            remark=body.remark,
        )
        log_operation(
            db,
            "填报管理",
            "编辑填报任务",
            "success",
            target_id=row.id,
            target_code=row.task_code,
            target_name=row.task_name,
            message=f"编辑填报任务：{row.task_name}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return task_to_item(db, row, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.delete("/tasks/{task_id}")
def api_delete_form_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = delete_form_task(db, user=user, task_id=task_id)
        log_operation(
            db,
            "填报管理",
            "删除填报任务",
            "success",
            target_id=row.id,
            target_code=row.task_code,
            target_name=row.task_name,
            message=f"删除填报任务：{row.task_name}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return {"ok": True}
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/submissions")
def api_list_form_submissions(
    project_id: Optional[int] = None,
    task_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    status: Optional[str] = Query(None),
    statuses: Optional[str] = Query(None),
    submitter_user: Optional[str] = Query(None),
    period_scope: Optional[str] = Query(None),
    period_key: Optional[str] = Query(None),
    mine: bool = False,
    include_data: bool = False,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_form_submissions(
            db,
            user=user,
            project_id=project_id,
            task_id=task_id,
            folder_id=folder_id,
            status=status,
            statuses=[item.strip() for item in statuses.split(",")] if statuses else None,
            submitter_user=submitter_user,
            period_scope=period_scope,
            period_key=period_key,
            mine=mine,
            include_data=include_data,
        )
    except FormFillError as exc:
        _raise_form_error(exc)


@router.post("/tasks/{task_id}/submissions")
def api_create_form_submission(
    task_id: int,
    body: SubmissionCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = create_form_submission(
            db,
            user=user,
            task_id=task_id,
            folder_id=body.folder_id,
            data=body.data,
            submit=body.submit,
            validation_result=body.validation_result,
        )
        log_operation(
            db,
            "填报管理",
            "提交填报数据" if body.submit else "保存填报草稿",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"{'提交' if body.submit else '保存'}填报数据：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/submissions/{submission_id}")
def api_get_form_submission(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = get_form_submission(db, user=user, submission_id=submission_id)
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _raise_form_error(exc)


@router.put("/submissions/{submission_id}")
def api_update_form_submission(
    submission_id: int,
    body: SubmissionUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = update_form_submission(
            db,
            user=user,
            submission_id=submission_id,
            data=body.data,
            validation_result=body.validation_result,
        )
        log_operation(
            db,
            "填报管理",
            "更新填报草稿",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"更新填报草稿：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/submit")
def api_submit_form_submission(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = submit_form_submission(db, user=user, submission_id=submission_id)
        log_operation(
            db,
            "填报管理",
            "提交填报数据",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"提交填报数据：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/copy-as-draft")
def api_copy_form_submission_as_draft(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = copy_form_submission_as_draft(db, user=user, submission_id=submission_id)
        log_operation(
            db,
            "填报管理",
            "复制填报草稿",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"复制填报提交为新草稿：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/review")
def api_review_form_submission(
    submission_id: int,
    body: SubmissionReviewRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = review_form_submission(
            db,
            user=user,
            submission_id=submission_id,
            action=body.action,
            comment=body.comment,
        )
        log_operation(
            db,
            "填报管理",
            "审核通过" if body.action == "approve" else "退回填报",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"{'审核通过' if body.action == 'approve' else '退回'}填报数据：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="审核通过" if body.action == "approve" else "退回填报",
            exc=exc,
            user=user,
        )
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/writeback-preview")
def api_generate_submission_writeback_preview(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = generate_submission_writeback_preview(
            db,
            user=user,
            submission_id=submission_id,
        )
        log_operation(
            db,
            "填报管理",
            "生成回写预演",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"生成填报回写预演：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="生成回写预演",
            exc=exc,
            user=user,
        )
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/prepare-writeback-backup")
def api_prepare_submission_writeback_backup(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = prepare_submission_writeback_backup(
            db,
            user=user,
            submission_id=submission_id,
        )
        log_operation(
            db,
            "填报管理",
            "生成回写前备份",
            "success",
            target_id=row.id,
            target_code=row.submission_code,
            target_name=row.submitter_user,
            message=f"生成填报回写前备份：{row.submission_code}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="生成回写前备份",
            exc=exc,
            user=user,
        )
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/execute-writeback")
def api_execute_submission_writeback(
    submission_id: int,
    body: SubmissionWritebackExecuteRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    if not body.confirm:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="执行填报回写",
            exc=FormFillError(t("form_fill.writeback_requires_confirmation"), 400),
            user=user,
        )
        raise HTTPException(400, t("form_fill.writeback_requires_confirmation"))
    try:
        row = execute_submission_writeback(
            db,
            user=user,
            submission_id=submission_id,
        )
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="执行填报回写",
            exc=exc,
            user=user,
        )
        _raise_form_error(exc)


@router.post("/submissions/{submission_id}/undo-writeback")
def api_undo_submission_writeback(
    submission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        row = undo_submission_writeback(db, user=user, submission_id=submission_id)
        db.commit()
        return submission_to_item(row, db=db, user=user)
    except FormFillError as exc:
        _log_failed_submission_action(
            db,
            submission_id=submission_id,
            operation_type="撤销填报回写",
            exc=exc,
            user=user,
        )
        _raise_form_error(exc)


# ── P5-3: multi-row / batch fill endpoints (gated on form.multi_row_enabled) ──

class BatchRowInput(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    row_uid: Optional[str] = None
    row_pk_value: Optional[str] = None
    operation_type: Optional[str] = None
    validation_result: Optional[dict[str, Any]] = None


class BatchCreateRequest(BaseModel):
    folder_id: Optional[int] = None
    task_id: Optional[int] = None
    partial_policy: str = "all_or_nothing"
    rows: list[BatchRowInput] = Field(default_factory=list)
    submit: bool = False


class BatchRowsUpdateRequest(BaseModel):
    rows: list[BatchRowInput] = Field(default_factory=list)
    partial_policy: Optional[str] = None


class BatchReviewRequest(BaseModel):
    action: str
    comment: Optional[str] = None
    row_decisions: Optional[list[dict[str, Any]]] = None


class BatchWritebackExecuteRequest(BaseModel):
    confirm: bool = False


def _log_failed_batch_action(db: Session, *, batch_id: int, operation_type: str,
                             exc: FormFillError, user: UserAccount) -> None:
    """Persist a failure audit even when the business transaction is rolled back."""
    try:
        db.rollback()
        batch = db.query(FormSubmissionBatch).filter(FormSubmissionBatch.id == batch_id).first()
        log_operation(
            db, "填报管理", operation_type, "failed",
            target_id=batch_id, target_code=batch.batch_code if batch else None,
            target_name=batch.submitter_user if batch else None,
            message=f"{operation_type}失败：{str(exc)}",
            operator=_username(user), project_id=batch.project_id if batch else None,
        )
        db.commit()
    except Exception:
        db.rollback()


@router.post("/forms/{form_id}/batches")
def api_create_form_batch(form_id: int, body: BatchCreateRequest,
                          db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    try:
        batch = create_form_batch(
            db, user=user, form_id=form_id, folder_id=body.folder_id, task_id=body.task_id,
            partial_policy=body.partial_policy, rows=[r.model_dump() for r in body.rows], submit=body.submit)
        log_operation(db, "填报管理", "提交批量填报" if body.submit else "保存批量草稿", "success",
                      target_id=batch.id, target_code=batch.batch_code, target_name=batch.submitter_user,
                      message=f"批量填报：{batch.batch_code} 状态 {batch.status}",
                      operator=_username(user), project_id=batch.project_id)
        db.commit()
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.get("/forms/{form_id}/batches")
def api_list_form_batches(form_id: int, status: Optional[str] = Query(None),
                          task_id: Optional[int] = Query(None), mine: bool = Query(False),
                          db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    try:
        batches = list_form_batches(db, user=user, form_id=form_id, status=status, task_id=task_id, mine=mine)
        return {"items": [batch_to_item(db, b, user=user) for b in batches]}
    except FormFillError as exc:
        _raise_form_error(exc)


@router.get("/batches/{batch_id}")
def api_get_form_batch(batch_id: int, db: Session = Depends(get_db),
                       user: UserAccount = Depends(get_current_user)):
    try:
        batch, _rows = get_form_batch(db, user=user, batch_id=batch_id)
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        _raise_form_error(exc)


@router.put("/batches/{batch_id}/rows")
def api_save_batch_rows(batch_id: int, body: BatchRowsUpdateRequest,
                        db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    try:
        batch = save_batch_rows(db, user=user, batch_id=batch_id,
                                rows=[r.model_dump() for r in body.rows], partial_policy=body.partial_policy)
        log_operation(db, "填报管理", "保存批量草稿", "success", target_id=batch.id,
                      target_code=batch.batch_code, target_name=batch.submitter_user,
                      message=f"保存批量草稿：{batch.batch_code}", operator=_username(user),
                      project_id=batch.project_id)
        db.commit()
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/batches/{batch_id}/validate")
def api_validate_batch(batch_id: int, db: Session = Depends(get_db),
                       user: UserAccount = Depends(get_current_user)):
    try:
        report = validate_batch(db, user=user, batch_id=batch_id)
        db.commit()
        return report
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/batches/{batch_id}/submit")
def api_submit_form_batch(batch_id: int, db: Session = Depends(get_db),
                          user: UserAccount = Depends(get_current_user)):
    try:
        batch = submit_form_batch(db, user=user, batch_id=batch_id)
        log_operation(db, "填报管理", "提交批量填报", "success", target_id=batch.id,
                      target_code=batch.batch_code, target_name=batch.submitter_user,
                      message=f"提交批量填报：{batch.batch_code} 状态 {batch.status}",
                      operator=_username(user), project_id=batch.project_id)
        db.commit()
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        _log_failed_batch_action(db, batch_id=batch_id, operation_type="提交批量填报", exc=exc, user=user)
        _raise_form_error(exc)


@router.post("/batches/{batch_id}/review")
def api_decide_batch_approval(batch_id: int, body: BatchReviewRequest,
                              db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    try:
        batch = decide_batch_approval(db, user=user, batch_id=batch_id, action=body.action,
                                      comment=body.comment, row_decisions=body.row_decisions)
        log_operation(db, "填报管理", "审批批量填报", "success", target_id=batch.id,
                      target_code=batch.batch_code, target_name=batch.submitter_user,
                      message=f"审批批量填报：{batch.batch_code} -> {batch.status}",
                      operator=_username(user), project_id=batch.project_id)
        db.commit()
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        db.rollback()
        _raise_form_error(exc)


@router.post("/batches/{batch_id}/execute-writeback")
def api_execute_form_batch_writeback(batch_id: int, body: BatchWritebackExecuteRequest,
                                     db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    if not body.confirm:
        _log_failed_batch_action(db, batch_id=batch_id, operation_type="执行批量填报回写",
                                 exc=FormFillError(t("form_fill.writeback_requires_confirmation"), 400), user=user)
        raise HTTPException(400, t("form_fill.writeback_requires_confirmation"))
    try:
        batch = execute_form_batch_writeback(db, user=user, batch_id=batch_id)
        log_operation(db, "填报管理", "执行批量填报回写", "success", target_id=batch.id,
                      target_code=batch.batch_code, target_name=batch.submitter_user,
                      message=f"批量回写：{batch.batch_code} 状态 {batch.status}",
                      operator=_username(user), project_id=batch.project_id)
        db.commit()
        return batch_to_item(db, batch, user=user, include_rows=True)
    except FormFillError as exc:
        _log_failed_batch_action(db, batch_id=batch_id, operation_type="执行批量填报回写", exc=exc, user=user)
        _raise_form_error(exc)
