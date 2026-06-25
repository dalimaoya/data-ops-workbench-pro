"""Fill approval decisions, data-review inspection, and task reminders."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Optional
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from app.models import (
    DataReviewRecord,
    FormApprovalRecord,
    FormFillTask,
    FormSubmission,
    FormTaskPeriod,
    FormTaskReminderLog,
    Notification,
    UserAccount,
    _now_bjt,
)
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    has_folder_permission,
    is_admin_scope,
)
from app.services import approval_engine
from app.utils.notifications import create_notification
from app.i18n import t

from ._common import (
    FormFillError,
    _COMPLETED_ASSIGNEE_STATUSES,
    _can_see_submission,
    _ensure_folder_action,
    _folder_display_name,
    _generate_code,
    _get_task_for_submission,
    _incomplete_task_folder_ids,
    _json_dumps,
    _json_loads,
    _task_target_folder_ids,
    _username,
    get_form_task,
)

from .periods import (
    _attach_submission_period_audit,
    _normalize_cycle,
    _period_code,
    _sync_assignee_on_submission,
    _task_current_period,
    compute_task_completion_rate,
    compute_task_integrity,
)

from .serializers import _approval_to_item

from .writeback import (
    execute_submission_writeback,
    generate_submission_writeback_preview,
    prepare_submission_writeback_backup,
)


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
        # 外部多渠道推送桥接:一键催办(manual)把提醒也发到订阅 form_fill_reminder 的外部渠道
        # (企微/钉钉/邮件/Webhook)——站内信对不常登录的填报人效果有限。定时(scheduled)路径已由
        # scheduler._notify_task_result 发外部,故这里只补 manual,避免重复发送。
        if trigger == "manual":
            try:
                from app.plugins.plugin_notification_push.routers import send_notification_safe
                send_notification_safe("form_fill_reminder", f"{full_title}\n{message}")
            except Exception:
                pass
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


VALID_FILL_APPROVAL_TYPE = {"fill_writeback", "fill_revise"}


VALID_FILL_APPROVAL_ACTION = {"approve", "return", "reject"}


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
    # 提交时即起审批引擎实例(若无),让"我的待办"从提交起就能看到待审节点(而非首次 decide 才有)
    approval_engine.get_or_start_instance(
        db, biz_type=approval_type, target_type="submission", target_id=submission.id,
        project_id=submission.project_id, initiator=submission.submitter_user,
        scope_form_id=submission.form_id, scope_dept_id=submission.folder_id)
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
        raise FormFillError(t("form_fill.submission_not_found"), 404)
    if row.status != "submitted":
        raise FormFillError(t("form_fill.approval_only_submitted"))
    if action not in VALID_FILL_APPROVAL_ACTION:
        raise FormFillError(t("form_fill.approval_action_invalid"))
    operator = _username(user)
    rec = _pending_fill_approval(db, row) or _open_fill_approval(db, row, requested_by=row.submitter_user)
    # 收编进审批引擎:引擎决定本次动作是否为终态(末节点/退回/驳回)。默认单节点流 =
    # 首个 approve 即终态 → 行为与改造前字节级一致。多节点时中间 approve 不写镜像。
    instance = approval_engine.get_or_start_instance(
        db, biz_type=rec.approval_type, target_type="submission", target_id=row.id,
        project_id=row.project_id, initiator=row.submitter_user,
        scope_form_id=row.form_id, scope_dept_id=row.folder_id,
    )
    # 鉴权:先定位 actor 所在分支节点(graph 可能多活动节点);配置具名节点用身份、默认/folder 节点用 folder 门。
    _task, _node = approval_engine.locate_actor_node(db, instance=instance, user=user)
    if not approval_engine.actor_authorized(db, instance=instance, user=user, node=_node):
        raise FormFillError(t("form_fill.approval_node_forbidden"), 403)
    if approval_engine.is_default_gate_node(instance, node=_node):
        _ensure_folder_action(db, user, row.project_id, row.folder_id, "approve")
    result = approval_engine.advance(db, instance=instance, action=action, user=user, comment=comment)
    if not result.terminal:
        # 中间节点通过:业务对象保持 submitted、审批记录保持 pending,仅记录节点推进。
        rec.updated_by = operator
        rec.updated_at = _now_bjt()
        db.flush()
        return row
    rec_status, sub_status, assignee_status, audit_stage = _FILL_APPROVAL_DECISION[result.decision]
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
    """direct submit_mode: auto-approve (audited) then run the standard preview/backup/execute chain.

    P2.2 注:direct = 无审批 bypass,**刻意不经审批引擎**(不建 ApprovalInstance),因为压根没有
    审批环节。若将来要让审计轨迹统一,可改为"单自动节点实例"(start_instance + advance(approve))。"""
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
        raise FormFillError(t("form_fill.approval_record_not_found"), 404)
    sub = db.query(FormSubmission).filter(FormSubmission.id == rec.target_id).first()
    if sub is None or not _can_see_submission(db, user, sub):
        raise FormFillError(t("form_fill.approval_view_forbidden"), 403)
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
        raise FormFillError(t("form_fill.review_type_invalid"))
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
        raise FormFillError(t("form_fill.review_type_not_implemented"), 400)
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
        raise FormFillError(t("form_fill.review_record_not_found"), 404)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "approve")
    if row.review_status == "resolved":
        raise FormFillError(t("form_fill.review_record_resolved"), 409)
    if row.review_status != "flagged":
        raise FormFillError(t("form_fill.review_only_flagged"), 400)
    row.review_status = "resolved"
    if comment:
        row.remark = comment
    row.updated_by = _username(user)
    db.flush()
    return row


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
