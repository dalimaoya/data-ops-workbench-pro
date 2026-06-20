"""Export orchestration for data maintenance routes."""

from __future__ import annotations

import json
import threading
from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import ExportTask
from app.services.data_export import (
    DataExportError,
    DataExportInputError,
    ExportTaskFileNotFoundError,
    ExportTaskNotFoundError,
    ExportTaskNotReadyError,
    create_batch_export_task,
    create_export_task,
    execute_batch_export,
    execute_template_export,
    get_export_task_download,
    list_export_task_items,
    run_async_batch_export_task,
    run_async_export_task,
)
from app.services.data_read import get_export_info
from app.services.maintenance_approval import get_username
from app.services.maintenance_lookup import MaintenanceLookupError, get_datasource, get_fields, get_table_config
from app.utils.crypto import decrypt_password


class MaintenanceExportActionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def execute_template_export_action(
    db: Session,
    *,
    table_config_id: int,
    export_dir: str,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    unlocked: Optional[str],
    user,
):
    table_config, datasource, fields = _get_context(db, table_config_id, user)
    try:
        return execute_template_export(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            export_dir=export_dir,
            export_type=export_type,
            keyword=keyword,
            field_filters=field_filters,
            operator_user=get_username(user),
            user_role=user.role if user else None,
            unlocked=unlocked,
            allow_insert_rows_in_sheet=True,
        )
    except DataExportInputError as exc:
        raise MaintenanceExportActionError(str(exc), status_code=400) from exc
    except ValueError as exc:
        raise MaintenanceExportActionError(str(exc), status_code=400) from exc
    except DataExportError as exc:
        raise MaintenanceExportActionError(str(exc)) from exc


def get_export_info_action(db: Session, *, table_config_id: int, user) -> dict:
    table_config, datasource, fields = _get_context(db, table_config_id, user)
    return get_export_info(
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=decrypt_password(datasource.password_encrypted),
    ).to_response()


def create_async_export_action(
    db: Session,
    *,
    table_config_id: int,
    export_dir: str,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    unlocked: Optional[str],
    user,
) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    task = create_export_task(
        db,
        table_config=table_config,
        export_type=export_type,
        keyword=keyword,
        field_filters=field_filters,
        unlocked=unlocked,
        operator_user=get_username(user),
    )
    worker = threading.Thread(
        target=run_async_export_task,
        kwargs={
            "task_id": task.task_id,
            "table_config_id": table_config_id,
            "export_type": export_type,
            "keyword": keyword,
            "field_filters": field_filters,
            "operator_user": get_username(user),
            "unlocked": unlocked,
            "export_dir": export_dir,
        },
        daemon=True,
    )
    worker.start()
    return {
        "task_id": task.task_id,
        "status": "processing",
        "message": t("data_maintenance.export_task_created"),
    }


def create_async_batch_export_action(
    db: Session,
    *,
    table_config_ids: list[int],
    export_dir: str,
    user,
) -> dict:
    if not table_config_ids:
        raise MaintenanceExportActionError(t("data_maintenance.no_tables_selected"), status_code=400)
    if len(table_config_ids) > 20:
        raise MaintenanceExportActionError(t("data_maintenance.too_many_tables"), status_code=400)
    first = None
    for table_config_id in table_config_ids:
        tc = _get_table_config(db, table_config_id, user)  # 逐表权限校验
        if first is None:
            first = tc
    task = create_batch_export_task(
        db,
        table_config=first,
        table_config_ids=table_config_ids,
        operator_user=get_username(user),
    )
    worker = threading.Thread(
        target=run_async_batch_export_task,
        kwargs={
            "task_id": task.task_id,
            "table_config_ids": table_config_ids,
            "export_dir": export_dir,
            "operator_user": get_username(user),
        },
        daemon=True,
    )
    worker.start()
    return {
        "task_id": task.task_id,
        "status": "processing",
        "message": t("data_maintenance.export_task_created"),
    }


def list_export_tasks_action(db: Session, *, project_id: Optional[int], page: int, page_size: int, user) -> dict:
    return list_export_task_items(
        db,
        project_id=project_id,
        page=page,
        page_size=page_size,
        operator_user=get_username(user),
        user_role=user.role if user else "readonly",
        user=user,
    )


def get_export_task_download_action(db: Session, *, task_id: str, user):
    try:
        task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
        if not task:
            raise ExportTaskNotFoundError(task_id)
        _get_table_config(db, task.table_config_id, user)
        return get_export_task_download(db, task_id=task_id)
    except ExportTaskNotFoundError as exc:
        raise MaintenanceExportActionError(t("data_maintenance.export_task_not_found"), status_code=404) from exc
    except ExportTaskNotReadyError as exc:
        raise MaintenanceExportActionError(t("data_maintenance.export_not_ready", status=exc.status), status_code=400) from exc
    except ExportTaskFileNotFoundError as exc:
        raise MaintenanceExportActionError(t("data_maintenance.export_file_not_found"), status_code=404) from exc


def execute_batch_export_action(
    db: Session,
    *,
    table_config_ids: list[int],
    export_dir: str,
    user,
):
    if not table_config_ids:
        raise MaintenanceExportActionError(t("data_maintenance.no_tables_selected"), status_code=400)
    if len(table_config_ids) > 20:
        raise MaintenanceExportActionError(t("data_maintenance.too_many_tables"), status_code=400)
    for table_config_id in table_config_ids:
        _get_table_config(db, table_config_id, user)

    result = execute_batch_export(
        db,
        table_config_ids=table_config_ids,
        export_dir=export_dir,
        operator_user=get_username(user),
        user_role=user.role if user else None,
    )
    if not result.exported_files:
        raise MaintenanceExportActionError(
            t("data_maintenance.all_export_failed", error=json.dumps(result.errors, ensure_ascii=False)),
            status_code=400,
        )
    return result


def _get_context(db: Session, table_config_id: int, user):
    table_config = _get_table_config(db, table_config_id, user)
    datasource = _get_datasource(db, table_config.datasource_id)
    fields = get_fields(db, table_config.id)
    return table_config, datasource, fields


def _get_table_config(db: Session, table_config_id: int, user):
    try:
        return get_table_config(db, table_config_id, user, action="export")
    except MaintenanceLookupError as exc:
        raise MaintenanceExportActionError(str(exc), status_code=exc.status_code) from exc


def _get_datasource(db: Session, datasource_id: int):
    try:
        return get_datasource(db, datasource_id)
    except MaintenanceLookupError as exc:
        raise MaintenanceExportActionError(str(exc), status_code=exc.status_code) from exc
