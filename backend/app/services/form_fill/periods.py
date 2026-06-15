"""Task period lifecycle: open/freeze/roll, assignee snapshot sync, completion
rate / integrity, and period audit payloads."""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import (
    FormFillTask,
    FormSubmission,
    FormTaskAssignee,
    FormTaskPeriod,
    UserAccount,
    _now_bjt,
)
from app.services.project_permissions import (
    list_permitted_folder_ids,
)

from ._common import (
    _COMPLETED_ASSIGNEE_STATUSES,
    _coerce_bjt,
    _get_task_for_submission,
    _incomplete_task_folder_ids,
    _json_dumps,
    _json_loads,
    _submission_activity_time,
    _task_target_folder_ids,
    get_form_task,
)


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
