"""APScheduler engine: initialize, load tasks, execute."""

from __future__ import annotations

import logging
import re
import traceback
from datetime import datetime
from types import SimpleNamespace
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import ScheduledTask, TaskExecutionLog, _now_bjt
from app.utils.audit import log_operation
from app.utils.notifications import notify_admins

logger = logging.getLogger("scheduler")

_scheduler: Optional[BackgroundScheduler] = None


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    return _scheduler


def _build_trigger(schedule: dict):
    """Build APScheduler trigger from schedule dict."""
    stype = schedule.get("type", "cron")
    if stype == "interval":
        kwargs = {}
        if "minutes" in schedule:
            kwargs["minutes"] = int(schedule["minutes"])
        if "hours" in schedule:
            kwargs["hours"] = int(schedule["hours"])
        if "days" in schedule:
            kwargs["days"] = int(schedule["days"])
        if not kwargs:
            kwargs["hours"] = 1  # default
        return IntervalTrigger(**kwargs)
    else:
        # cron
        kwargs = {}
        for field in ("year", "month", "day", "week", "day_of_week", "hour", "minute", "second"):
            if field in schedule:
                kwargs[field] = schedule[field]
        if not kwargs:
            kwargs = {"hour": 6, "minute": 0}
        return CronTrigger(**kwargs)


def _execute_task(task_id: int):
    """Execute a scheduled task by type."""
    db: Session = SessionLocal()
    started_at = _now_bjt()
    task = None
    log_entry = TaskExecutionLog(
        task_id=task_id,
        started_at=started_at,
        status="running",
    )
    try:
        task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
        if not task:
            return

        db.add(log_entry)
        db.flush()

        result_summary = ""
        if task.type == "health_check":
            result_summary = _run_health_check(db, task)
        elif task.type == "platform_backup":
            result_summary = _run_platform_backup(db, task)
        elif task.type == "data_export":
            result_summary = _run_data_export(db, task)
        elif task.type == "form_fill_reminder":
            result_summary = _run_form_fill_reminders(db, task)
        else:
            result_summary = f"Unknown task type: {task.type}"

        if _result_is_task_failure(result_summary):
            raise RuntimeError(result_summary)

        log_entry.status = "success"
        log_entry.result_summary = result_summary[:1000] if result_summary else "OK"
        log_entry.finished_at = _now_bjt()
        _record_task_result(db, task, "success", result_summary, log_entry.id)

        task.last_run = _now_bjt()
        # Update next_run from scheduler job (independent try-except to avoid
        # marking the task as failed when next_run_time is unavailable, e.g.
        # manual trigger scenario)
        try:
            scheduler = get_scheduler()
            job = scheduler.get_job(f"task_{task_id}")
            if job and job.next_run_time:
                task.next_run = job.next_run_time
        except Exception:
            logger.debug("Could not update next_run for task %d", task_id)

        db.commit()
        _notify_task_result(task, "success", result_summary)
    except Exception as e:
        logger.error("Task %d failed: %s", task_id, traceback.format_exc())
        log_entry.status = "failed"
        log_entry.error_message = str(e)[:1000]
        log_entry.finished_at = _now_bjt()
        try:
            if task:
                _record_task_result(db, task, "failed", str(e)[:1000], log_entry.id)
            db.commit()
        except Exception:
            db.rollback()
        try:
            task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()
            if task:
                _notify_task_result(task, "failed", str(e)[:1000])
        except Exception:
            pass
    finally:
        db.close()


def _notify_task_result(task: ScheduledTask, status: str, message: str) -> None:
    """Bridge scheduler execution results into external notification subscriptions."""
    try:
        from app.plugins.plugin_notification_push.routers import send_notification
    except Exception:
        return
    try:
        if status == "failed":
            send_notification("task_fail", f"定时任务「{task.name}」执行失败：{message}")
            return
        if task.type == "health_check" and _health_check_error_count(message) > 0:
            send_notification("health_alert", f"定时健康巡检「{task.name}」发现异常：{message}")
        elif task.type == "data_export":
            send_notification("export", f"定时导出任务「{task.name}」已触发：{message}")
        elif (
            task.type == "form_fill_reminder"
            and not message.startswith("Form fill reminders: 0 tasks")
            and ", 0 notifications" not in message
        ):
            send_notification("form_fill_reminder", f"填报任务提醒「{task.name}」已触发：{message}")
    except Exception:
        logger.debug("Failed to send scheduler notification", exc_info=True)


def _record_task_result(db: Session, task: ScheduledTask, status: str, message: str, log_id: int | None) -> None:
    safe_message = (message or "OK")[:800]
    status_label = "成功" if status == "success" else "失败"
    log_operation(
        db,
        "定时任务",
        "执行任务",
        status,
        target_id=task.id,
        target_name=task.name,
        message=f"定时任务「{task.name}」执行{status_label}: {safe_message}",
        operator="scheduler",
        project_id=_task_project_id(db, task),
    )

    notification = _build_task_notification(task, status, safe_message)
    if not notification:
        return
    title, ntype, related_url = notification
    try:
        notify_admins(
            db,
            title,
            safe_message,
            ntype=ntype,
            related_url=related_url or f"/log-center?tab=scheduler&task_execution_id={log_id or ''}",
        )
    except Exception:
        pass


def _build_task_notification(task: ScheduledTask, status: str, message: str) -> tuple[str, str, str] | None:
    if status == "failed":
        return (f"定时任务失败：{task.name}", "error", "/log-center?tab=scheduler")
    if task.type == "health_check" and _health_check_error_count(message) > 0:
        return (f"健康巡检异常：{task.name}", "warning", "/health-check")
    if task.type == "data_export":
        return (f"定时导出已触发：{task.name}", "success", "/log-center?tab=export-tasks")
    if task.type == "platform_backup":
        return (f"平台备份已完成：{task.name}", "success", "/platform-backup")
    return None


def _task_config(task: ScheduledTask) -> dict:
    if not task.config_json:
        return {}
    try:
        import json
        value = json.loads(task.config_json)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _task_project_id(db: Session, task: ScheduledTask) -> int:
    config = _task_config(task)
    if task.type == "data_export":
        table_config_id = config.get("table_config_id")
        if table_config_id:
            try:
                table_config_id = int(table_config_id)
            except Exception:
                return 1
            try:
                from app.models import TableConfig
                row = db.query(TableConfig.project_id).filter(
                    TableConfig.id == table_config_id,
                    TableConfig.is_deleted == 0,
                ).first()
                if row and row[0]:
                    return int(row[0])
            except Exception:
                return 1
    if task.type == "form_fill_reminder" and config.get("project_id"):
        try:
            return int(config["project_id"])
        except Exception:
            return 1
    return 1


def _health_check_error_count(summary: str | None) -> int:
    match = re.search(r"(\d+)\s+errors", summary or "")
    return int(match.group(1)) if match else 0


def _result_is_task_failure(summary: str | None) -> bool:
    if not summary:
        return False
    return summary.startswith((
        "Health check error:",
        "Backup error:",
        "Export error:",
        "No table_config_id",
        "Unknown task type:",
    ))


def _run_health_check(db: Session, task: ScheduledTask) -> str:
    """Execute health check task by importing and calling the health check logic."""
    try:
        import uuid
        from app.models import DatasourceConfig, TableConfig, HealthCheckResult
        from app.utils.crypto import decrypt_password
        from app.utils.remote_db import _connect, compute_structure_hash

        batch_no = "HC_SCH_" + _now_bjt().strftime("%Y%m%d%H%M%S") + "_" + uuid.uuid4().hex[:4].upper()
        datasources = db.query(DatasourceConfig).filter(
            DatasourceConfig.is_deleted == 0,
            DatasourceConfig.status != "disabled",
        ).all()

        ok_count = 0
        err_count = 0
        for ds in datasources:
            try:
                pwd = decrypt_password(ds.password_encrypted)
                import time
                t0 = time.time()
                conn = _connect(ds.db_type, ds.host, ds.port, ds.username, pwd,
                                ds.database_name, ds.schema_name, ds.charset, ds.connect_timeout_seconds or 10)
                elapsed = int((time.time() - t0) * 1000)
                conn.close()
                db.add(HealthCheckResult(
                    project_id=ds.project_id or 1,
                    check_batch_no=batch_no, datasource_id=ds.id,
                    check_item="connection", check_status="ok",
                    check_message=f"Connected in {elapsed}ms",
                    response_time_ms=elapsed, operator_user="scheduler",
                ))
                ok_count += 1
            except Exception as e:
                db.add(HealthCheckResult(
                    project_id=ds.project_id or 1,
                    check_batch_no=batch_no, datasource_id=ds.id,
                    check_item="connection", check_status="error",
                    check_message=str(e)[:500], operator_user="scheduler",
                ))
                err_count += 1
        db.commit()
        return f"Health check done: {ok_count} ok, {err_count} errors (batch {batch_no})"
    except Exception as e:
        return f"Health check error: {str(e)}"


def _run_platform_backup(db: Session, task: ScheduledTask) -> str:
    """Execute platform backup task."""
    try:
        import json
        from app.services.platform_backup_create import create_platform_backup

        config = {}
        if task.config_json:
            try:
                config = json.loads(task.config_json)
            except Exception:
                config = {}
        req = SimpleNamespace(
            include_logs=bool(config.get("include_logs", False)),
            include_backups=bool(config.get("include_backups", False)),
            format="zip",
        )
        result = create_platform_backup(req, db, SimpleNamespace(username="scheduler"))
        data = result.get("data", {}) if isinstance(result, dict) else {}
        return f"Backup created: {data.get('filename', '-')}"
    except Exception as e:
        raise RuntimeError(f"Backup error: {str(e)}") from e


def _run_data_export(db: Session, task: ScheduledTask) -> str:
    """Execute data export task."""
    import json
    config = {}
    if task.config_json:
        try:
            config = json.loads(task.config_json)
        except Exception:
            pass
    table_config_id = config.get("table_config_id")
    if not table_config_id:
        return "No table_config_id in task config"

    try:
        from app.models import TableConfig
        from app.services.data_export import create_export_task, run_async_export_task
        from app.services.maintenance_paths import EXPORT_DIR

        table_config = db.query(TableConfig).filter(
            TableConfig.id == table_config_id,
            TableConfig.is_deleted == 0,
            TableConfig.status == "enabled",
        ).first()
        if not table_config:
            return f"Export error: table_config_id {table_config_id} not found or disabled"

        export_task = create_export_task(
            db,
            table_config=table_config,
            export_type="all",
            keyword=None,
            field_filters=None,
            unlocked=None,
            operator_user="scheduler",
        )

        import threading
        t = threading.Thread(
            target=run_async_export_task,
            kwargs={
                "task_id": export_task.task_id,
                "table_config_id": table_config_id,
                "export_type": "all",
                "keyword": None,
                "field_filters": None,
                "operator_user": "scheduler",
                "unlocked": None,
                "export_dir": EXPORT_DIR,
            },
            daemon=True,
        )
        t.start()
        return f"Export task {export_task.task_id} created for table {table_config_id}"
    except Exception as e:
        return f"Export error: {str(e)}"


def _run_form_fill_reminders(db: Session, task: ScheduledTask) -> str:
    """Execute form-fill due/overdue reminder scan."""
    import json
    try:
        from app.services.form_fill import scan_form_fill_task_reminders

        config = {}
        if task.config_json:
            try:
                config = json.loads(task.config_json)
            except Exception:
                config = {}
        result = scan_form_fill_task_reminders(
            db,
            due_within_hours=int(config.get("due_within_hours") or 24),
            include_overdue=bool(config.get("include_overdue", True)),
            suppress_within_hours=int(config.get("suppress_within_hours") or 12),
            project_id=config.get("project_id"),
            folder_id=config.get("folder_id"),
        )
        # P2: roll auto_period task periods on the SAME entry/transaction — no new APScheduler job.
        from app.services.form_fill import roll_auto_periods
        roll_auto_periods(db, project_id=config.get("project_id"))
        db.commit()
        return str(result.get("summary") or "Form fill reminders: done")
    except Exception as e:
        db.rollback()
        raise RuntimeError(f"Form fill reminder error: {str(e)}") from e


def add_task_to_scheduler(task: ScheduledTask):
    """Add or replace a task in the APScheduler."""
    import json
    scheduler = get_scheduler()
    job_id = f"task_{task.id}"

    # Remove existing job if any
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass

    if not task.enabled:
        return

    schedule = {}
    if task.schedule_json:
        try:
            schedule = json.loads(task.schedule_json)
        except Exception:
            schedule = {"type": "cron", "hour": 6, "minute": 0}

    trigger = _build_trigger(schedule)
    scheduler.add_job(
        _execute_task,
        trigger=trigger,
        args=[task.id],
        id=job_id,
        replace_existing=True,
        misfire_grace_time=300,
    )

    # Update next_run
    job = scheduler.get_job(job_id)
    if job and job.next_run_time:
        db = SessionLocal()
        try:
            t = db.query(ScheduledTask).filter(ScheduledTask.id == task.id).first()
            if t:
                t.next_run = job.next_run_time
                db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()


def remove_task_from_scheduler(task_id: int):
    """Remove a task from APScheduler."""
    scheduler = get_scheduler()
    try:
        scheduler.remove_job(f"task_{task_id}")
    except Exception:
        pass


def init_scheduler():
    """Initialize APScheduler and load all enabled tasks."""
    scheduler = get_scheduler()
    if scheduler.running:
        return

    db = SessionLocal()
    try:
        tasks = db.query(ScheduledTask).filter(ScheduledTask.enabled == 1).all()
        for task in tasks:
            try:
                add_task_to_scheduler(task)
            except Exception as e:
                logger.error("Failed to load task %d: %s", task.id, str(e))
    finally:
        db.close()

    scheduler.start()
    logger.info("Scheduler started with %d jobs", len(scheduler.get_jobs()))


def shutdown_scheduler():
    """Shut down the scheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
