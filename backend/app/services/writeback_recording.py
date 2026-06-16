"""Shared writeback-result recording helpers."""

from __future__ import annotations

import json
from typing import Optional

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.models import FieldChangeLog, TableConfig, WritebackLog
from app.utils.audit import log_operation
from app.utils.notifications import notify_user_by_username


def record_writeback_activity(
    db: Session,
    table_config: TableConfig,
    *,
    writeback_batch_no: str,
    backup_version_no: str,
    total_row_count: int,
    success_row_count: int,
    failed_row_count: int,
    inserted_row_count: int = 0,
    updated_row_count: int = 0,
    deleted_row_count: int = 0,
    skipped_row_count: int = 0,
    status: str,
    message: str,
    failed_details: Optional[list[dict]] = None,
    change_logs: Optional[list[dict]] = None,
    operator_user: str = "system",
    started_at=None,
    finished_at=None,
    import_task_id: int = 0,
    operation_module: str = "数据维护",
    operation_type: str = "执行回写",
    operation_message: Optional[str] = None,
    notification_title: Optional[str] = None,
    notification_message: Optional[str] = None,
    notification_url: Optional[str] = None,
) -> WritebackLog:
    failed_details = failed_details or []
    change_logs = change_logs or []
    writeback_log = WritebackLog(
        project_id=table_config.project_id,
        writeback_batch_no=writeback_batch_no,
        import_task_id=import_task_id,
        table_config_id=table_config.id,
        datasource_id=table_config.datasource_id,
        backup_version_no=backup_version_no,
        total_row_count=total_row_count,
        success_row_count=success_row_count,
        failed_row_count=failed_row_count,
        skipped_row_count=skipped_row_count,
        inserted_row_count=inserted_row_count,
        updated_row_count=updated_row_count,
        deleted_row_count=deleted_row_count,
        writeback_status=status,
        writeback_message=message,
        failed_detail_json=json.dumps(failed_details, ensure_ascii=False) if failed_details else None,
        operator_user=operator_user,
        started_at=started_at,
        finished_at=finished_at,
    )
    db.add(writeback_log)
    db.flush()

    for change in change_logs:
        db.add(FieldChangeLog(
            writeback_log_id=writeback_log.id,
            row_pk_value=change["row_pk_value"],
            field_name=change["field_name"],
            old_value=change["old_value"],
            new_value=change["new_value"],
            change_type=change["change_type"],
            # P5 (gated): multi-row batch passes the audit anchor; single-row change
            # dicts lack this key -> .get returns None -> zero behavior change.
            submission_row_id=change.get("submission_row_id"),
        ))

    log_operation(
        db,
        operation_module,
        operation_type,
        status,
        target_id=table_config.id,
        target_name=table_config.table_name,
        message=operation_message or message,
        operator=operator_user,
        project_id=table_config.project_id,
    )

    if notification_title and notification_message:
        notification_type = "success" if status == "success" else ("error" if status == "failed" else "warning")
        related_url = notification_url
        if not related_url or related_url == "/log-center":
            related_url = f"/log-center?tab=writeback&writeback_batch_no={writeback_batch_no}"
        try:
            notify_user_by_username(
                db,
                operator_user,
                notification_title,
                notification_message,
                ntype=notification_type,
                related_url=related_url,
            )
        except Exception:
            pass
        _send_external_writeback_notification(db, f"{notification_title}：{notification_message}")

    return writeback_log


def _send_external_writeback_notification(db: Session, message: str) -> None:
    try:
        bind = db.get_bind()
        if not inspect(bind).has_table("notification_subscription"):
            return
        has_subscriber = db.execute(
            text("SELECT 1 FROM notification_subscription WHERE event_type = :event_type LIMIT 1"),
            {"event_type": "writeback"},
        ).first()
        if not has_subscriber:
            return

        from app.plugins.plugin_notification_push.routers import send_notification

        send_notification("writeback", message)
    except Exception:
        pass
