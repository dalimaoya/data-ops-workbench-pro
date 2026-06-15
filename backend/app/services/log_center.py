"""Query services for the log center."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.i18n import t
from app.models import (
    DatasourceConfig,
    FieldChangeLog,
    ImportTaskLog,
    ScheduledTask,
    SystemOperationLog,
    TableConfig,
    TaskExecutionLog,
    TemplateExportLog,
    UserAccount,
    WritebackLog,
)
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    apply_related_table_resource_any_permission_filter,
    apply_related_table_resource_permission_filter,
    has_resource_permission,
    is_admin_scope,
)


def _is_log_admin(user: UserAccount) -> bool:
    return user.role in ("admin", "superadmin")


def _apply_user_scope(query, model, user: UserAccount):
    if not _is_log_admin(user):
        return query.filter(model.operator_user == user.username)
    return query


def _effective_project_id(db: Session, user: UserAccount, project_id: int | None) -> int | None:
    if _is_log_admin(user):
        return project_id
    return resolve_project_id(db, project_id)


def _parse_time(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _apply_time_range(query, column, start_time: str | None, end_time: str | None):
    start = _parse_time(start_time)
    end = _parse_time(end_time)
    if start:
        query = query.filter(column >= start)
    if end:
        query = query.filter(column <= end)
    return query


def _iso(value):
    return value.isoformat() if value else None


def _paginate(query, order_column, page: int, page_size: int):
    total = query.count()
    rows = query.order_by(order_column.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return total, rows


def _table_ids_by_name(db: Session, table_name: str | None) -> list[int] | None:
    if not table_name:
        return None
    return [
        row[0]
        for row in db.query(TableConfig.id)
        .filter(TableConfig.table_name.contains(table_name))
        .all()
    ]


def _apply_table_name_filter(db: Session, query, model, table_name: str | None):
    table_ids = _table_ids_by_name(db, table_name)
    if table_ids is None:
        return query, False
    if not table_ids:
        return query, True
    return query.filter(model.table_config_id.in_(table_ids)), False


def _apply_table_permission_filter(db: Session, query, model, user: UserAccount, project_id: int | None):
    return apply_related_table_resource_permission_filter(
        db,
        query,
        table_id_column=model.table_config_id,
        user=user,
        project_id=project_id,
        action="view",
    )


def _apply_writeback_table_permission_filter(db: Session, query, model, user: UserAccount, project_id: int | None):
    return apply_related_table_resource_any_permission_filter(
        db,
        query,
        table_id_column=model.table_config_id,
        user=user,
        project_id=project_id,
        actions=("view", "writeback"),
    )


def _has_writeback_log_permission(db: Session, user: UserAccount, writeback_log: WritebackLog) -> bool:
    if _is_log_admin(user):
        return True
    project_id = writeback_log.project_id or 1
    return has_resource_permission(
        db,
        user=user,
        project_id=project_id,
        resource_type="table_config",
        resource_id=writeback_log.table_config_id,
        action="view",
    ) or has_resource_permission(
        db,
        user=user,
        project_id=project_id,
        resource_type="table_config",
        resource_id=writeback_log.table_config_id,
        action="writeback",
    )


def _datasource_map(db: Session, rows) -> dict[int, DatasourceConfig]:
    ids = {row.datasource_id for row in rows if row.datasource_id}
    if not ids:
        return {}
    return {row.id: row for row in db.query(DatasourceConfig).filter(DatasourceConfig.id.in_(ids)).all()}


def _table_map(db: Session, rows) -> dict[int, TableConfig]:
    ids = {row.table_config_id for row in rows if row.table_config_id}
    if not ids:
        return {}
    return {row.id: row for row in db.query(TableConfig).filter(TableConfig.id.in_(ids)).all()}


def _import_task_map(db: Session, rows) -> dict[int, ImportTaskLog]:
    ids = {row.import_task_id for row in rows if row.import_task_id}
    if not ids:
        return {}
    return {row.id: row for row in db.query(ImportTaskLog).filter(ImportTaskLog.id.in_(ids)).all()}


def list_system_log_modules(db: Session, user: UserAccount) -> dict:
    query = db.query(SystemOperationLog.operation_module).filter(
        SystemOperationLog.operation_module.isnot(None)
    )
    if not _is_log_admin(user):
        query = query.filter(SystemOperationLog.operator_user == user.username)
    rows = query.distinct().order_by(SystemOperationLog.operation_module.asc()).limit(100).all()
    return {"items": [row[0] for row in rows if row[0]]}


def list_system_operation_logs(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None = None,
    operation_module: str | None,
    operation_type: str | None,
    target_name: str | None,
    operator_user: str | None,
    operation_status: str | None,
    start_time: str | None,
    end_time: str | None,
    page: int,
    page_size: int,
) -> dict:
    query = _apply_user_scope(db.query(SystemOperationLog), SystemOperationLog, user)

    if project_id:
        query = query.filter(SystemOperationLog.project_id == project_id)
    if operation_module:
        query = query.filter(SystemOperationLog.operation_module.contains(operation_module))
    if operation_type:
        query = query.filter(SystemOperationLog.operation_type.contains(operation_type))
    if target_name:
        query = query.filter(SystemOperationLog.target_name.contains(target_name))
    if operator_user:
        query = query.filter(SystemOperationLog.operator_user.contains(operator_user))
    if operation_status:
        query = query.filter(SystemOperationLog.operation_status == operation_status)
    query = _apply_time_range(query, SystemOperationLog.created_at, start_time, end_time)

    total, rows = _paginate(query, SystemOperationLog.id, page, page_size)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "project_id": row.project_id,
                "operation_type": row.operation_type,
                "operation_module": row.operation_module,
                "target_id": row.target_id,
                "target_code": row.target_code,
                "target_name": row.target_name,
                "operation_status": row.operation_status,
                "operation_message": row.operation_message,
                "request_method": row.request_method,
                "request_path": row.request_path,
                "operator_user": row.operator_user,
                "operator_ip": row.operator_ip,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ],
    }


def list_template_export_logs(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None = None,
    datasource_id: int | None,
    table_name: str | None,
    operator_user: str | None,
    start_time: str | None,
    end_time: str | None,
    page: int,
    page_size: int,
) -> dict:
    query = _apply_user_scope(db.query(TemplateExportLog), TemplateExportLog, user)
    effective_project_id = _effective_project_id(db, user, project_id)
    if effective_project_id:
        query = query.filter(TemplateExportLog.project_id == effective_project_id)
    if datasource_id:
        query = query.filter(TemplateExportLog.datasource_id == datasource_id)
    if operator_user:
        query = query.filter(TemplateExportLog.operator_user.contains(operator_user))
    query = _apply_time_range(query, TemplateExportLog.created_at, start_time, end_time)
    query, is_empty = _apply_table_name_filter(db, query, TemplateExportLog, table_name)
    if is_empty:
        return {"total": 0, "items": []}
    query = _apply_table_permission_filter(db, query, TemplateExportLog, user, effective_project_id)

    total, rows = _paginate(query, TemplateExportLog.id, page, page_size)
    datasources = _datasource_map(db, rows)
    tables = _table_map(db, rows)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "project_id": row.project_id,
                "export_batch_no": row.export_batch_no,
                "datasource_id": row.datasource_id,
                "datasource_name": datasources[row.datasource_id].datasource_name if row.datasource_id in datasources else None,
                "table_config_id": row.table_config_id,
                "table_name": tables[row.table_config_id].table_name if row.table_config_id in tables else None,
                "table_alias": tables[row.table_config_id].table_alias if row.table_config_id in tables else None,
                "export_type": row.export_type,
                "row_count": row.row_count,
                "field_count": row.field_count,
                "template_version": row.template_version,
                "file_name": row.file_name,
                "operator_user": row.operator_user,
                "remark": row.remark,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ],
    }


def list_import_task_logs(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None = None,
    datasource_id: int | None,
    table_name: str | None,
    operator_user: str | None,
    validation_status: str | None,
    start_time: str | None,
    end_time: str | None,
    page: int,
    page_size: int,
) -> dict:
    query = _apply_user_scope(db.query(ImportTaskLog), ImportTaskLog, user)
    effective_project_id = _effective_project_id(db, user, project_id)
    if effective_project_id:
        query = query.filter(ImportTaskLog.project_id == effective_project_id)
    if datasource_id:
        query = query.filter(ImportTaskLog.datasource_id == datasource_id)
    if operator_user:
        query = query.filter(ImportTaskLog.operator_user.contains(operator_user))
    if validation_status:
        query = query.filter(ImportTaskLog.validation_status == validation_status)
    query = _apply_time_range(query, ImportTaskLog.created_at, start_time, end_time)
    query, is_empty = _apply_table_name_filter(db, query, ImportTaskLog, table_name)
    if is_empty:
        return {"total": 0, "items": []}
    query = _apply_table_permission_filter(db, query, ImportTaskLog, user, effective_project_id)

    total, rows = _paginate(query, ImportTaskLog.id, page, page_size)
    datasources = _datasource_map(db, rows)
    tables = _table_map(db, rows)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "project_id": row.project_id,
                "import_batch_no": row.import_batch_no,
                "datasource_id": row.datasource_id,
                "datasource_name": datasources[row.datasource_id].datasource_name if row.datasource_id in datasources else None,
                "table_config_id": row.table_config_id,
                "table_name": tables[row.table_config_id].table_name if row.table_config_id in tables else None,
                "table_alias": tables[row.table_config_id].table_alias if row.table_config_id in tables else None,
                "import_file_name": row.import_file_name,
                "template_version": row.template_version,
                "total_row_count": row.total_row_count,
                "passed_row_count": row.passed_row_count,
                "warning_row_count": row.warning_row_count,
                "failed_row_count": row.failed_row_count,
                "diff_row_count": row.diff_row_count,
                "validation_status": row.validation_status,
                "validation_message": row.validation_message,
                "import_status": row.import_status,
                "operator_user": row.operator_user,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ],
    }


def list_writeback_logs(
    db: Session,
    user: UserAccount,
    *,
    project_id: int | None = None,
    datasource_id: int | None,
    table_name: str | None,
    operator_user: str | None,
    writeback_status: str | None,
    writeback_batch_no: str | None,
    start_time: str | None,
    end_time: str | None,
    page: int,
    page_size: int,
    keyword: str | None = None,
) -> dict:
    query = db.query(WritebackLog)
    effective_project_id = _effective_project_id(db, user, project_id)
    if effective_project_id:
        query = query.filter(WritebackLog.project_id == effective_project_id)
    if datasource_id:
        query = query.filter(WritebackLog.datasource_id == datasource_id)
    if operator_user:
        query = query.filter(WritebackLog.operator_user.contains(operator_user))
    if writeback_status:
        query = query.filter(WritebackLog.writeback_status == writeback_status)
    if writeback_batch_no:
        query = query.filter(WritebackLog.writeback_batch_no.contains(writeback_batch_no))
    if keyword:
        normalized_keyword = keyword.strip()
        if normalized_keyword:
            query = query.filter(or_(
                WritebackLog.writeback_batch_no.contains(normalized_keyword),
                WritebackLog.backup_version_no.contains(normalized_keyword),
                WritebackLog.writeback_message.contains(normalized_keyword),
            ))
    query = _apply_time_range(query, WritebackLog.created_at, start_time, end_time)
    query, is_empty = _apply_table_name_filter(db, query, WritebackLog, table_name)
    if is_empty:
        return {"total": 0, "items": []}
    query = _apply_writeback_table_permission_filter(db, query, WritebackLog, user, effective_project_id)

    total, rows = _paginate(query, WritebackLog.id, page, page_size)
    datasources = _datasource_map(db, rows)
    tables = _table_map(db, rows)
    import_tasks = _import_task_map(db, rows)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "project_id": row.project_id,
                "writeback_batch_no": row.writeback_batch_no,
                "import_task_id": row.import_task_id,
                "datasource_id": row.datasource_id,
                "datasource_name": datasources[row.datasource_id].datasource_name if row.datasource_id in datasources else None,
                "table_config_id": row.table_config_id,
                "table_name": tables[row.table_config_id].table_name if row.table_config_id in tables else None,
                "table_alias": tables[row.table_config_id].table_alias if row.table_config_id in tables else None,
                "backup_version_no": row.backup_version_no,
                "file_name": import_tasks[row.import_task_id].import_file_name if row.import_task_id in import_tasks else None,
                "total_row_count": row.total_row_count,
                "success_row_count": row.success_row_count,
                "failed_row_count": row.failed_row_count,
                "skipped_row_count": row.skipped_row_count,
                "writeback_status": row.writeback_status,
                "writeback_message": row.writeback_message,
                "failed_detail_json": row.failed_detail_json,
                "operator_user": row.operator_user,
                "inserted_row_count": row.inserted_row_count,
                "updated_row_count": row.updated_row_count,
                "deleted_row_count": row.deleted_row_count,
                "started_at": _iso(row.started_at),
                "finished_at": _iso(row.finished_at),
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ],
    }


def list_task_execution_logs(
    db: Session,
    user: UserAccount,
    *,
    task_name: str | None,
    task_type: str | None,
    status: str | None,
    start_time: str | None,
    end_time: str | None,
    page: int,
    page_size: int,
) -> dict:
    if not _is_log_admin(user):
        return {"total": 0, "items": []}

    query = db.query(TaskExecutionLog)
    if status:
        query = query.filter(TaskExecutionLog.status == status)
    query = _apply_time_range(query, TaskExecutionLog.started_at, start_time, end_time)

    task_query = db.query(ScheduledTask)
    if task_name:
        task_query = task_query.filter(ScheduledTask.name.contains(task_name))
    if task_type:
        task_query = task_query.filter(ScheduledTask.type == task_type)
    if task_name or task_type:
        task_ids = [row.id for row in task_query.all()]
        if not task_ids:
            return {"total": 0, "items": []}
        query = query.filter(TaskExecutionLog.task_id.in_(task_ids))

    total, rows = _paginate(query, TaskExecutionLog.id, page, page_size)
    task_ids = {row.task_id for row in rows}
    task_map = {
        task.id: task
        for task in db.query(ScheduledTask).filter(ScheduledTask.id.in_(task_ids)).all()
    } if task_ids else {}

    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "task_id": row.task_id,
                "task_name": task_map[row.task_id].name if row.task_id in task_map else f"task-{row.task_id}",
                "task_type": task_map[row.task_id].type if row.task_id in task_map else None,
                "status": row.status,
                "result_summary": row.result_summary,
                "error_message": row.error_message,
                "started_at": _iso(row.started_at),
                "finished_at": _iso(row.finished_at),
            }
            for row in rows
        ],
    }


def list_writeback_field_changes(
    db: Session,
    user: UserAccount,
    *,
    writeback_log_id: int,
    field_name: str | None,
    change_type: str | None,
    page: int,
    page_size: int,
) -> dict:
    writeback_log = db.query(WritebackLog).filter(WritebackLog.id == writeback_log_id).first()
    if not writeback_log:
        raise HTTPException(404, t("log.writeback_not_found"))
    if not _has_writeback_log_permission(db, user, writeback_log):
        raise HTTPException(404, t("log.writeback_not_found"))

    query = db.query(FieldChangeLog).filter(FieldChangeLog.writeback_log_id == writeback_log_id)
    if field_name:
        query = query.filter(FieldChangeLog.field_name == field_name)
    if change_type:
        query = query.filter(FieldChangeLog.change_type == change_type)

    total = query.count()
    rows = query.order_by(FieldChangeLog.id).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "writeback_log_id": row.writeback_log_id,
                "row_pk_value": row.row_pk_value,
                "field_name": row.field_name,
                "old_value": row.old_value,
                "new_value": row.new_value,
                "change_type": row.change_type,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ],
    }
