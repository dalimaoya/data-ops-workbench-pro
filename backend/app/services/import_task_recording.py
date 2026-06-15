"""Persist import validation task logs and their diff payloads."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import ImportTaskLog, TableConfig
from app.services.import_validation import ImportValidationResult
from app.services.table_backup import generate_batch_no
from app.utils.audit import log_operation


def _send_external_notification(event_type: str, message: str) -> None:
    try:
        from app.plugins.plugin_notification_push.routers import send_notification_safe

        send_notification_safe(event_type, message)
    except Exception:
        pass


@dataclass
class RecordedImportTask:
    log: ImportTaskLog
    errors: list[dict]
    warnings: list[dict]
    ai_warnings: list[dict]
    original_task_id: Optional[int] = None

    def to_response(
        self,
        *,
        include_warnings_list: bool = False,
        include_ai_warnings: bool = False,
        error_limit: Optional[int] = 100,
    ) -> dict:
        errors = self.errors if error_limit is None else self.errors[:error_limit]
        response = {
            "task_id": self.log.id,
            "import_batch_no": self.log.import_batch_no,
            "validation_status": self.log.validation_status,
            "total": self.log.total_row_count,
            "passed": self.log.passed_row_count,
            "failed": self.log.failed_row_count,
            "warnings": self.log.warning_row_count,
            "diff_count": self.log.diff_row_count,
            "new_count": self.log.new_row_count,
            "errors": errors,
        }
        if include_warnings_list:
            response["warnings_list"] = self.warnings[:50]
        if include_ai_warnings:
            response["ai_warnings"] = self.ai_warnings[:100]
            response["ai_warnings_count"] = len(self.ai_warnings)
        if self.original_task_id is not None:
            response["original_task_id"] = self.original_task_id
        return response


def record_import_failure(
    db: Session,
    table_config: TableConfig,
    *,
    datasource_id: int,
    related_export_batch_no: Optional[str],
    import_file_name: str,
    import_file_path: str,
    template_version: int,
    errors: list[dict],
    warnings: list[dict],
    validation_message: str,
    operation_type: str,
    operation_message_template: str,
    operator_user: str,
    original_task_id: Optional[int] = None,
) -> RecordedImportTask:
    batch_no = generate_batch_no("IMP")
    log = ImportTaskLog(
        project_id=table_config.project_id,
        import_batch_no=batch_no,
        table_config_id=table_config.id,
        datasource_id=datasource_id,
        related_export_batch_no=related_export_batch_no,
        import_file_name=import_file_name,
        import_file_path=import_file_path,
        template_version=template_version,
        total_row_count=0,
        passed_row_count=0,
        warning_row_count=len(warnings),
        failed_row_count=len(errors),
        diff_row_count=0,
        new_row_count=0,
        validation_status="failed",
        validation_message=validation_message,
        error_detail_json=json.dumps(errors, ensure_ascii=False),
        import_status="validated",
        operator_user=operator_user,
    )
    db.add(log)
    db.flush()
    log_operation(
        db,
        "数据维护",
        operation_type,
        "failed",
        target_id=table_config.id,
        target_name=table_config.table_name,
        message=_format_message(
            operation_message_template,
            batch_no=batch_no,
            file_name=import_file_name,
            total_rows=0,
            passed_rows=0,
            failed_rows=len(errors),
            diff_rows=0,
            new_rows=0,
            original_task_id=original_task_id,
        ),
        operator=operator_user,
        project_id=table_config.project_id,
    )
    db.commit()
    _send_external_notification(
        "import",
        "导入校验失败：表「%s」文件 %s，失败 %d 项，批次 %s" % (
            table_config.table_alias or table_config.table_name,
            import_file_name,
            len(errors),
            batch_no,
        ),
    )
    return RecordedImportTask(log=log, errors=errors, warnings=warnings, ai_warnings=[], original_task_id=original_task_id)


def record_import_validation_result(
    db: Session,
    table_config: TableConfig,
    validation: ImportValidationResult,
    *,
    datasource_id: int,
    related_export_batch_no: Optional[str],
    import_file_name: str,
    import_file_path: str,
    template_version: int,
    upload_dir: str,
    validation_message_template: str,
    operation_type: str,
    operation_message_template: str,
    operator_user: str,
    original_task_id: Optional[int] = None,
) -> RecordedImportTask:
    batch_no = generate_batch_no("IMP")
    format_args = {
        "batch_no": batch_no,
        "file_name": import_file_name,
        "total_rows": validation.total_rows,
        "passed_rows": validation.passed_rows,
        "failed_rows": validation.failed_rows,
        "diff_rows": len(validation.diff_rows),
        "new_rows": len(validation.new_rows),
        "original_task_id": original_task_id,
    }
    log = ImportTaskLog(
        project_id=table_config.project_id,
        import_batch_no=batch_no,
        table_config_id=table_config.id,
        datasource_id=datasource_id,
        related_export_batch_no=related_export_batch_no,
        import_file_name=import_file_name,
        import_file_path=import_file_path,
        template_version=template_version,
        total_row_count=validation.total_rows,
        passed_row_count=validation.passed_rows,
        warning_row_count=len(validation.warnings),
        failed_row_count=validation.failed_rows,
        diff_row_count=len(validation.diff_rows),
        new_row_count=len(validation.new_rows),
        validation_status=validation.validation_status,
        validation_message=_format_message(validation_message_template, **format_args),
        error_detail_json=json.dumps(validation.errors, ensure_ascii=False) if validation.errors else None,
        import_status="validated",
        operator_user=operator_user,
    )
    db.add(log)
    db.flush()
    _write_import_diff_file(upload_dir, log.id, validation)
    log_operation(
        db,
        "数据维护",
        operation_type,
        validation.validation_status,
        target_id=table_config.id,
        target_name=table_config.table_name,
        message=_format_message(operation_message_template, **format_args),
        operator=operator_user,
        project_id=table_config.project_id,
    )
    db.commit()
    _send_external_notification(
        "import",
        "导入校验%s：表「%s」文件 %s，总计 %d 行，通过 %d，失败 %d，差异 %d，批次 %s" % (
            "通过" if validation.validation_status == "success" else "完成",
            table_config.table_alias or table_config.table_name,
            import_file_name,
            validation.total_rows,
            validation.passed_rows,
            validation.failed_rows,
            len(validation.diff_rows),
            batch_no,
        ),
    )
    return RecordedImportTask(
        log=log,
        errors=validation.errors,
        warnings=validation.warnings,
        ai_warnings=validation.ai_warnings,
        original_task_id=original_task_id,
    )


def _write_import_diff_file(upload_dir: str, task_id: int, validation: ImportValidationResult) -> str:
    diff_file = os.path.join(upload_dir, f"diff_{task_id}.json")
    diff_payload = {
        "diff_rows": validation.diff_rows,
        "new_rows": validation.new_rows,
        "import_data": [
            {"row_num": row["row_num"], "data": row["data"], "pk_key": row["pk_key"]}
            for row in validation.data_rows
            if not row["errors"]
        ],
    }
    with open(diff_file, "w", encoding="utf-8") as file_obj:
        json.dump(diff_payload, file_obj, ensure_ascii=False)
    return diff_file


def _format_message(template: str, **kwargs) -> str:
    return template.format(**kwargs)
