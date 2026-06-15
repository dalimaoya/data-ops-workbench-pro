"""Import task orchestration for data maintenance routes."""

from __future__ import annotations

import os

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import ImportTaskLog
from app.services.import_reports import (
    ImportReportDependencyError,
    ImportReportNoDiffData,
    ImportReportNotFound,
    build_import_diff_response,
    generate_compare_report,
    generate_diff_report,
    import_task_to_response,
)
from app.services.import_template_parser import ImportTemplateParseError
from app.services.import_validation import ImportValidationError
from app.services.import_validation_flow import RETRY_IMPORT_MESSAGES, run_import_validation_flow
from app.services.import_writeback import (
    ImportWritebackDiffNotFound,
    ImportWritebackError,
    ImportWritebackNoData,
    execute_import_writeback,
)
from app.services.maintenance_approval import create_approval_request, get_username, needs_approval
from app.services.maintenance_lookup import MaintenanceLookupError, get_datasource, get_fields, get_table_config
from app.utils.crypto import decrypt_password


class MaintenanceImportTaskError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def get_import_task_or_error(db: Session, task_id: int) -> ImportTaskLog:
    task = db.query(ImportTaskLog).filter(ImportTaskLog.id == task_id).first()
    if not task:
        raise MaintenanceImportTaskError(t("data_maintenance.import_task_not_found"), status_code=404)
    return task


def get_import_diff_response(db: Session, *, task_id: int, upload_dir: str, user=None) -> dict:
    task = get_import_task_or_error(db, task_id)
    try:
        table_config = get_table_config(db, task.table_config_id, user)
        return build_import_diff_response(task=task, table_config=table_config, upload_dir=upload_dir)
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc
    except ImportReportNotFound as exc:
        raise MaintenanceImportTaskError(t("data_maintenance.diff_not_found"), status_code=404) from exc


def get_diff_report_download(db: Session, *, task_id: int, upload_dir: str, export_dir: str, user=None):
    task = get_import_task_or_error(db, task_id)
    try:
        get_table_config(db, task.table_config_id, user, action="export")
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc
    try:
        return generate_diff_report(task=task, upload_dir=upload_dir, export_dir=export_dir)
    except ImportReportNotFound as exc:
        raise MaintenanceImportTaskError(t("data_maintenance.diff_not_found"), status_code=404) from exc
    except ImportReportNoDiffData as exc:
        raise MaintenanceImportTaskError(t("data_maintenance.no_diff_data"), status_code=400) from exc


def retry_import_validation_task(
    db: Session,
    *,
    task_id: int,
    upload_dir: str,
    operator_user: str,
    user=None,
) -> dict:
    task = get_import_task_or_error(db, task_id)
    if task.validation_status not in ("failed", "partial"):
        raise MaintenanceImportTaskError(t("data_maintenance.revalidate_status_error"), status_code=400)
    if not task.import_file_path or not os.path.isfile(task.import_file_path):
        raise MaintenanceImportTaskError(t("data_maintenance.upload_file_not_found"), status_code=404)

    try:
        table_config = get_table_config(db, task.table_config_id, user, action="import")
        datasource = get_datasource(db, table_config.datasource_id)
        fields = get_fields(db, table_config.id)
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc

    try:
        recorded = run_import_validation_flow(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            file_name=task.import_file_name,
            file_path=task.import_file_path,
            upload_dir=upload_dir,
            operator_user=operator_user,
            messages=RETRY_IMPORT_MESSAGES,
            original_task_id=task_id,
        )
    except ImportTemplateParseError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=400) from exc
    except ImportValidationError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=500) from exc

    if recorded.log.validation_status == "failed" and recorded.log.total_row_count == 0:
        return recorded.to_response()
    return recorded.to_response(include_ai_warnings=True)


def get_import_task_detail(db: Session, task_id: int, *, user=None) -> dict:
    task = get_import_task_or_error(db, task_id)
    try:
        get_table_config(db, task.table_config_id, user, action="view")
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc
    return import_task_to_response(task)


def execute_import_task_writeback(
    db: Session,
    *,
    task_id: int,
    upload_dir: str,
    user,
) -> dict:
    task = get_import_task_or_error(db, task_id)
    if task.import_status not in ("validated",):
        raise MaintenanceImportTaskError(t("data_maintenance.import_status_not_allow_writeback", status=task.import_status), status_code=400)
    if task.validation_status == "failed":
        raise MaintenanceImportTaskError(t("data_maintenance.all_validation_failed"), status_code=400)

    try:
        table_config = get_table_config(db, task.table_config_id, user, action="writeback")
        datasource = get_datasource(db, table_config.datasource_id)
        fields = get_fields(db, table_config.id)
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc

    if needs_approval(db, user):
        return create_approval_request(
            db,
            user,
            table_config_id=task.table_config_id,
            request_type="writeback",
            import_task_id=task_id,
        )

    try:
        return execute_import_writeback(
            db,
            task=task,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            diff_file_path=os.path.join(upload_dir, f"diff_{task_id}.json"),
            operator_user=get_username(user),
        ).to_response()
    except ImportWritebackDiffNotFound as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=404) from exc
    except ImportWritebackNoData as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=400) from exc
    except ImportWritebackError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=500) from exc


def get_compare_report_download(
    db: Session,
    *,
    table_config_id: int,
    import_task_id: int,
    upload_dir: str,
    export_dir: str,
    report_format: str,
    operator_user: str,
    user=None,
):
    task = get_import_task_or_error(db, import_task_id)
    try:
        table_config = get_table_config(db, table_config_id, user, action="export")
        return generate_compare_report(
            db,
            table_config=table_config,
            task=task,
            upload_dir=upload_dir,
            export_dir=export_dir,
            report_format=report_format,
            operator_user=operator_user,
        )
    except MaintenanceLookupError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=exc.status_code) from exc
    except ImportReportNotFound as exc:
        raise MaintenanceImportTaskError(t("data_maintenance.diff_not_found"), status_code=404) from exc
    except ImportReportNoDiffData as exc:
        raise MaintenanceImportTaskError(t("data_maintenance.no_diff_data"), status_code=400) from exc
    except ImportReportDependencyError as exc:
        raise MaintenanceImportTaskError(str(exc), status_code=400) from exc
