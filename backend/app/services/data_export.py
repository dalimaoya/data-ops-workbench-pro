"""Shared execution service for managed-table exports."""

from __future__ import annotations

import json
import os
import zipfile
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.i18n import t
from app.models import (
    DatasourceConfig,
    ExportTask,
    FieldConfig,
    ProjectFolder,
    ProjectResourceBinding,
    TableConfig,
    TemplateExportLog,
    UserAccount,
    _now_bjt,
)
from app.services.data_read import DataReadError, DataReadInputError, query_table_rows
from app.services.export_template import ExportTemplateFile, build_export_template_file
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    apply_related_table_resource_permission_filter,
    is_admin_scope,
)
from app.services.table_backup import generate_batch_no
from app.utils.audit import log_operation
from app.utils.crypto import decrypt_password
from app.utils.notifications import notify_admins, notify_user_by_username
from app.utils.permissions import get_permitted_datasource_ids


class DataExportError(RuntimeError):
    pass


class DataExportInputError(ValueError):
    pass


class ExportTaskNotFoundError(LookupError):
    pass


class ExportTaskNotReadyError(RuntimeError):
    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


class ExportTaskFileNotFoundError(FileNotFoundError):
    pass


@dataclass
class ExportedTemplate:
    template_file: ExportTemplateFile

    @property
    def batch_no(self) -> str:
        return self.template_file.batch_no

    @property
    def file_name(self) -> str:
        return self.template_file.file_name

    @property
    def file_path(self) -> str:
        return self.template_file.file_path

    @property
    def row_count(self) -> int:
        return self.template_file.row_count

    @property
    def field_count(self) -> int:
        return self.template_file.field_count


@dataclass
class BatchExportResult:
    zip_name: str
    zip_path: str
    exported_files: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    @property
    def exported_count(self) -> int:
        return len(self.exported_files)


@dataclass
class ExportTaskDownload:
    file_path: str
    file_name: str
    media_type: str = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def execute_template_export(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    export_dir: str,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    operator_user: str,
    user_role: Optional[str] = None,
    unlocked: Optional[str] = None,
    allow_insert_rows_in_sheet: bool = True,
    operation_type: str = "导出模板",
    remark: Optional[str] = None,
    commit: bool = True,
) -> ExportedTemplate:
    export_fields = [field for field in fields if field.include_in_export]
    if not export_fields:
        raise DataExportInputError(t("data_maintenance.no_export_fields"))

    raw_rows = _query_export_rows(
        table_config,
        datasource,
        export_fields,
        datasource_password,
        export_type=export_type,
        keyword=keyword,
        field_filters=field_filters,
    )
    template_file = build_export_template_file(
        table_config,
        export_fields,
        raw_rows,
        export_dir,
        user_role=user_role,
        unlocked=unlocked,
        batch_no=generate_batch_no("EXP"),
        allow_insert_rows_in_sheet=allow_insert_rows_in_sheet,
    )
    _record_export_log(
        db,
        table_config=table_config,
        template_file=template_file,
        export_type=export_type,
        keyword=keyword,
        field_filters=field_filters,
        operator_user=operator_user,
        operation_type=operation_type,
        remark=remark,
    )
    if commit:
        db.commit()
    return ExportedTemplate(template_file=template_file)


def create_export_task(
    db: Session,
    *,
    table_config: TableConfig,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    unlocked: Optional[str],
    operator_user: str,
) -> ExportTask:
    task = ExportTask(
        project_id=table_config.project_id,
        task_id=generate_batch_no("ETK"),
        table_config_id=table_config.id,
        datasource_id=table_config.datasource_id,
        export_type=export_type,
        export_filters_json=json.dumps(
            {"keyword": keyword, "field_filters": field_filters, "unlocked": unlocked},
            ensure_ascii=False,
        ) if keyword or field_filters or unlocked else None,
        status="processing",
        operator_user=operator_user,
    )
    db.add(task)
    db.flush()
    log_operation(
        db,
        "数据维护",
        "创建导出任务",
        "success",
        target_id=table_config.id,
        target_code=task.task_id,
        target_name=table_config.table_name,
        message="创建导出任务 %s，表 %s，类型 %s" % (
            task.task_id,
            table_config.table_name,
            export_type,
        ),
        operator=operator_user,
        project_id=table_config.project_id,
    )
    db.commit()
    return task


def list_export_task_items(
    db: Session,
    *,
    project_id: Optional[int],
    page: int,
    page_size: int,
    operator_user: str,
    user_role: str,
    user: Optional[UserAccount] = None,
) -> dict:
    query = db.query(ExportTask)
    effective_project_id = project_id
    if user and not is_admin_scope(user):
        effective_project_id = resolve_project_id(db, project_id)
    if effective_project_id:
        query = query.filter(ExportTask.project_id == effective_project_id)
    if user and not is_admin_scope(user):
        query = query.filter(ExportTask.operator_user == operator_user)
        permitted_ids = get_permitted_datasource_ids(db, user)
        if permitted_ids is not None:
            if not permitted_ids:
                return {"total": 0, "items": []}
            query = query.filter(ExportTask.datasource_id.in_(permitted_ids))
        query = apply_related_table_resource_permission_filter(
            db,
            query,
            table_id_column=ExportTask.table_config_id,
            user=user,
            project_id=effective_project_id,
            action="export",
        )
    elif not user and user_role not in {"admin", "superadmin"}:
        query = query.filter(ExportTask.operator_user == operator_user)

    total = query.count()
    rows = (
        query
        .order_by(ExportTask.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {"total": total, "items": [_export_task_to_item(db, task) for task in rows]}


def get_export_task_download(db: Session, *, task_id: str) -> ExportTaskDownload:
    task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
    if not task:
        raise ExportTaskNotFoundError(task_id)
    if task.status != "completed":
        raise ExportTaskNotReadyError(task.status)
    if not task.file_path or not os.path.isfile(task.file_path):
        raise ExportTaskFileNotFoundError(task_id)
    file_name = task.file_name or "export.xlsx"
    return ExportTaskDownload(
        file_path=task.file_path,
        file_name=file_name,
        media_type="application/zip" if file_name.lower().endswith(".zip") else ExportTaskDownload.media_type,
    )


def run_async_export_task(
    *,
    task_id: str,
    table_config_id: int,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    operator_user: str,
    unlocked: Optional[str],
    export_dir: str,
) -> None:
    db = SessionLocal()
    try:
        task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
        if not task:
            return

        table_config = db.query(TableConfig).filter(TableConfig.id == table_config_id).first()
        if not table_config:
            _mark_export_task_failed(db, task, t("data_maintenance.table_not_found"))
            return
        datasource = db.query(DatasourceConfig).filter(DatasourceConfig.id == table_config.datasource_id).first()
        if not datasource:
            _mark_export_task_failed(db, task, t("data_maintenance.datasource_not_found"))
            return
        fields = (
            db.query(FieldConfig)
            .filter(FieldConfig.table_config_id == table_config_id, FieldConfig.is_deleted == 0)
            .order_by(FieldConfig.field_order_no)
            .all()
        )

        exported = execute_template_export(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            export_dir=export_dir,
            export_type=export_type,
            keyword=keyword,
            field_filters=field_filters,
            operator_user=operator_user,
            user_role=None,
            unlocked=unlocked,
            allow_insert_rows_in_sheet=False,
            operation_type="异步导出模板",
            commit=False,
        )

        task.status = "completed"
        task.row_count = exported.row_count
        task.file_name = exported.file_name
        task.file_path = exported.file_path
        task.finished_at = _now_bjt()
        _notify_export_task_result(
            db,
            operator_user=operator_user,
            title="导出完成",
            message=(
                "表「%s」的导出已完成，共 %d 行数据" % (
                    table_config.table_alias or table_config.table_name,
                    exported.row_count,
                )
            ),
            ntype="success",
        )
        db.commit()
    except Exception as exc:
        task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
        if task:
            _mark_export_task_failed(db, task, str(exc)[:1000])
    finally:
        db.close()


def create_batch_export_task(
    db: Session,
    *,
    table_config: TableConfig,
    table_config_ids: list[int],
    operator_user: str,
) -> ExportTask:
    """Create an async task row for a multi-table (zip) export. The task is
    anchored to the first selected table; the full id list is stashed in filters."""
    task = ExportTask(
        project_id=table_config.project_id,
        task_id=generate_batch_no("BETK"),
        table_config_id=table_config.id,
        datasource_id=table_config.datasource_id,
        export_type="batch",
        export_filters_json=json.dumps({"batch": True, "table_config_ids": table_config_ids}, ensure_ascii=False),
        status="processing",
        operator_user=operator_user,
    )
    db.add(task)
    db.flush()
    log_operation(
        db, "数据维护", "创建批量导出任务", "success",
        target_id=table_config.id, target_code=task.task_id, target_name=table_config.table_name,
        message="创建批量导出任务 %s，共 %d 张表" % (task.task_id, len(table_config_ids)),
        operator=operator_user, project_id=table_config.project_id,
    )
    db.commit()
    return task


def run_async_batch_export_task(
    *,
    task_id: str,
    table_config_ids: list[int],
    export_dir: str,
    operator_user: str,
) -> None:
    db = SessionLocal()
    try:
        task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
        if not task:
            return
        result = execute_batch_export(
            db,
            table_config_ids=table_config_ids,
            export_dir=export_dir,
            operator_user=operator_user,
            user_role=None,
        )
        if not result.exported_files:
            _mark_export_task_failed(
                db, task,
                t("data_maintenance.all_export_failed", error=json.dumps(result.errors, ensure_ascii=False))[:1000],
            )
            return
        task.status = "completed"
        task.row_count = len(result.exported_files)
        task.file_name = result.zip_name
        task.file_path = result.zip_path
        task.finished_at = _now_bjt()
        _notify_export_task_result(
            db,
            operator_user=operator_user,
            title="批量导出完成",
            message="批量导出已完成，共 %d 张表打包" % len(result.exported_files),
            ntype="success",
        )
        db.commit()
    except Exception as exc:
        task = db.query(ExportTask).filter(ExportTask.task_id == task_id).first()
        if task:
            _mark_export_task_failed(db, task, str(exc)[:1000])
    finally:
        db.close()


def _zip_safe_segment(name: str) -> str:
    """清掉路径/文件名里的非法字符,用于 zip 内的目录/文件名段。"""
    for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|"):
        name = (name or "").replace(ch, "_")
    return name.strip() or "_"


def _table_folder_name(db: Session, table_config: TableConfig) -> str:
    """库表归属目录名(走 ProjectResourceBinding);未归类返回「未归类」。"""
    binding = db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.resource_type == "table_config",
        ProjectResourceBinding.resource_id == table_config.id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    if binding and binding.folder_id:
        folder = db.query(ProjectFolder).filter(ProjectFolder.id == binding.folder_id).first()
        if folder:
            return folder.folder_name
    return "未归类"


def _friendly_export_name(table_config: TableConfig) -> str:
    """zip 内单表文件名:中文名_物理表名.xlsx(中文名缺/同名时只用物理名)。"""
    alias = table_config.table_alias or ""
    if alias and alias != table_config.table_name:
        base = f"{alias}_{table_config.table_name}"
    else:
        base = table_config.table_name
    return f"{_zip_safe_segment(base)}.xlsx"


def execute_batch_export(
    db: Session,
    *,
    table_config_ids: list[int],
    export_dir: str,
    operator_user: str,
    user_role: Optional[str],
) -> BatchExportResult:
    zip_batch = generate_batch_no("BEXP")
    zip_name = "batch_export_%s.zip" % zip_batch
    zip_path = os.path.join(export_dir, zip_name)
    result = BatchExportResult(zip_name=zip_name, zip_path=zip_path)

    # 跟踪每张表的 (导出文件, 目录名, 友好文件名),用于 zip 内按目录分文件夹 + 中文名
    export_meta: list[tuple[str, str, str]] = []

    for table_config_id in table_config_ids:
        try:
            table_config = db.query(TableConfig).filter(
                TableConfig.id == table_config_id,
                TableConfig.is_deleted == 0,
                TableConfig.status == "enabled",
            ).first()
            if not table_config:
                result.errors.append({"table_config_id": table_config_id, "error": t("data_maintenance.table_not_found")})
                continue
            datasource = db.query(DatasourceConfig).filter(
                DatasourceConfig.id == table_config.datasource_id,
                DatasourceConfig.is_deleted == 0,
            ).first()
            if not datasource:
                result.errors.append({"table_config_id": table_config_id, "error": t("data_maintenance.datasource_not_found")})
                continue
            fields = (
                db.query(FieldConfig)
                .filter(FieldConfig.table_config_id == table_config_id, FieldConfig.is_deleted == 0)
                .order_by(FieldConfig.field_order_no)
                .all()
            )
            exported = execute_template_export(
                db,
                table_config=table_config,
                datasource=datasource,
                fields=fields,
                datasource_password=decrypt_password(datasource.password_encrypted),
                export_dir=export_dir,
                export_type="all",
                keyword=None,
                field_filters=None,
                operator_user=operator_user,
                user_role=user_role,
                unlocked=None,
                allow_insert_rows_in_sheet=False,
                operation_type="批量导出",
                remark="批量导出 %s" % zip_batch,
                commit=False,
            )
            result.exported_files.append(exported.file_path)
            export_meta.append((
                exported.file_path,
                _table_folder_name(db, table_config),
                _friendly_export_name(table_config),
            ))
        except Exception as exc:
            result.errors.append({"table_config_id": table_config_id, "error": str(exc)})

    if result.exported_files:
        # 多个不同目录 → zip 内按目录分文件夹;否则平铺。文件名用中文友好名。
        use_subdirs = len({m[1] for m in export_meta}) > 1
        seen: set[str] = set()
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for file_path, folder_name, inner in export_meta:
                arc = f"{_zip_safe_segment(folder_name)}/{inner}" if use_subdirs else inner
                while arc in seen:  # 防重名
                    arc = f"{arc[:-5]}_1.xlsx"
                seen.add(arc)
                zip_file.write(file_path, arc)
    _record_batch_export_operation(
        db,
        result=result,
        selected_count=len(table_config_ids),
        zip_batch=zip_batch,
        operator_user=operator_user,
    )
    db.commit()
    return result


def get_batch_export_status(result: BatchExportResult, selected_count: int) -> str:
    if result.exported_count == selected_count and not result.errors:
        return "success"
    if result.exported_count > 0:
        return "partial"
    return "failed"


def _query_export_rows(
    table_config: TableConfig,
    datasource: DatasourceConfig,
    export_fields: list[FieldConfig],
    datasource_password: str,
    *,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
) -> list:
    try:
        return query_table_rows(
            table_config=table_config,
            datasource=datasource,
            fields=export_fields,
            datasource_password=datasource_password,
            keyword=keyword if export_type == "current" else None,
            field_filters=field_filters if export_type == "current" else None,
        )
    except DataReadInputError:
        raise
    except DataReadError as exc:
        raise DataExportError(str(exc)) from exc


def _export_task_to_item(db: Session, task: ExportTask) -> dict:
    table_config = db.query(TableConfig).filter(TableConfig.id == task.table_config_id).first()
    return {
        "id": task.id,
        "project_id": task.project_id,
        "task_id": task.task_id,
        "table_config_id": task.table_config_id,
        "table_name": table_config.table_name if table_config else None,
        "table_alias": table_config.table_alias if table_config else None,
        "export_type": task.export_type,
        "status": task.status,
        "row_count": task.row_count,
        "file_name": task.file_name,
        "error_message": task.error_message,
        "operator_user": task.operator_user,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }


def _record_export_log(
    db: Session,
    *,
    table_config: TableConfig,
    template_file: ExportTemplateFile,
    export_type: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    operator_user: str,
    operation_type: str,
    remark: Optional[str],
) -> None:
    db.add(TemplateExportLog(
        project_id=table_config.project_id,
        export_batch_no=template_file.batch_no,
        table_config_id=table_config.id,
        datasource_id=table_config.datasource_id,
        export_type=export_type,
        row_count=template_file.row_count,
        field_count=template_file.field_count,
        template_version=table_config.config_version,
        file_name=template_file.file_name,
        file_path=template_file.file_path,
        export_filters_json=json.dumps(
            {"keyword": keyword, "field_filters": field_filters},
            ensure_ascii=False,
        ) if keyword or field_filters else None,
        operator_user=operator_user,
        remark=remark,
    ))
    log_operation(
        db,
        "数据维护",
        operation_type,
        "success",
        target_id=table_config.id,
        target_name=table_config.table_name,
        message="%s %s，%d 行" % (operation_type, template_file.file_name, template_file.row_count),
        operator=operator_user,
        project_id=table_config.project_id,
    )


def _record_batch_export_operation(
    db: Session,
    *,
    result: BatchExportResult,
    selected_count: int,
    zip_batch: str,
    operator_user: str,
) -> None:
    status = get_batch_export_status(result, selected_count)

    message = "批量导出 %d/%d 张表，%d 个错误" % (
        result.exported_count,
        selected_count,
        len(result.errors),
    )
    if result.errors:
        error_sample = json.dumps(result.errors[:3], ensure_ascii=False)
        if len(result.errors) > 3:
            error_sample += " ..."
        message = "%s；错误样例：%s" % (message, error_sample)
    if len(message) > 1000:
        message = message[:997] + "..."

    log_operation(
        db,
        "数据维护",
        "批量导出",
        status,
        target_code=zip_batch,
        target_name=result.zip_name,
        message=message,
        operator=operator_user,
    )


def _mark_export_task_failed(db: Session, task: ExportTask, message: str) -> None:
    task.status = "failed"
    task.error_message = message
    task.finished_at = _now_bjt()
    table_config = db.query(TableConfig).filter(TableConfig.id == task.table_config_id).first()
    table_name = table_config.table_alias or table_config.table_name if table_config else str(task.table_config_id)
    safe_message = message[:900]
    log_operation(
        db,
        "数据维护",
        "异步导出模板",
        "failed",
        target_id=task.table_config_id,
        target_code=task.task_id,
        target_name=table_config.table_name if table_config else None,
        message="导出任务 %s 失败：%s" % (task.task_id, safe_message),
        operator=task.operator_user,
    )
    _notify_export_task_result(
        db,
        operator_user=task.operator_user,
        title="导出失败",
        message="表「%s」的导出任务失败：%s" % (table_name, safe_message),
        ntype="error",
    )
    db.commit()


def _notify_export_task_result(db: Session, *, operator_user: str, title: str, message: str, ntype: str) -> None:
    if operator_user == "scheduler":
        notify_admins(db, title, message, ntype=ntype, related_url="/log-center?tab=export-tasks")
        return
    notify_user_by_username(db, operator_user, title, message, ntype=ntype, related_url="/log-center?tab=export-tasks")
