"""Orchestrate import template parsing, validation, and task recording."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, FieldConfig, TableConfig
from app.services.import_task_recording import RecordedImportTask, record_import_failure, record_import_validation_result
from app.services.import_template_parser import parse_import_template
from app.services.import_validation import validate_import_rows_and_diff


@dataclass(frozen=True)
class ImportValidationMessages:
    validation_message_template: str
    operation_type: str
    operation_message_template: str
    field_missing_message: str
    field_missing_operation_message_template: str


FIRST_IMPORT_MESSAGES = ImportValidationMessages(
    validation_message_template="总计 {total_rows} 行，通过 {passed_rows}（含新增 {new_rows}），失败 {failed_rows}，差异 {diff_rows} 处",
    operation_type="导入模板",
    operation_message_template="导入模板 {file_name}，{total_rows} 行，通过 {passed_rows}（新增 {new_rows}），失败 {failed_rows}",
    field_missing_message="主键字段缺失",
    field_missing_operation_message_template="导入模板 {file_name} 失败：主键字段缺失",
)

RETRY_IMPORT_MESSAGES = ImportValidationMessages(
    validation_message_template="重新校验: 总计 {total_rows} 行，通过 {passed_rows}，失败 {failed_rows}，差异 {diff_rows} 处",
    operation_type="重新校验",
    operation_message_template="重新校验导入 {batch_no}（原任务 #{original_task_id}），{total_rows} 行，通过 {passed_rows}，失败 {failed_rows}",
    field_missing_message="重新校验失败: 主键字段缺失",
    field_missing_operation_message_template="重新校验导入 {batch_no}（原任务 #{original_task_id}）失败：主键字段缺失",
)


def run_import_validation_flow(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    file_name: str,
    file_path: str,
    upload_dir: str,
    operator_user: str,
    messages: ImportValidationMessages,
    original_task_id: Optional[int] = None,
) -> RecordedImportTask:
    parsed_template = parse_import_template(db, file_path, table_config.id, table_config, fields)
    meta = parsed_template.meta

    if any(error["type"] == "field_missing" for error in parsed_template.errors):
        return record_import_failure(
            db,
            table_config,
            datasource_id=table_config.datasource_id,
            related_export_batch_no=meta.get("export_batch_no"),
            import_file_name=file_name,
            import_file_path=file_path,
            template_version=parsed_template.meta_version,
            errors=parsed_template.errors,
            warnings=parsed_template.warnings,
            validation_message=messages.field_missing_message,
            operation_type=messages.operation_type,
            operation_message_template=messages.field_missing_operation_message_template,
            operator_user=operator_user,
            original_task_id=original_task_id,
        )

    validation = validate_import_rows_and_diff(
        db,
        parsed_template,
        table_config,
        datasource,
        fields,
        datasource_password,
    )
    return record_import_validation_result(
        db,
        table_config,
        validation,
        datasource_id=table_config.datasource_id,
        related_export_batch_no=meta.get("export_batch_no"),
        import_file_name=file_name,
        import_file_path=file_path,
        template_version=parsed_template.meta_version,
        upload_dir=upload_dir,
        validation_message_template=messages.validation_message_template,
        operation_type=messages.operation_type,
        operation_message_template=messages.operation_message_template,
        operator_user=operator_user,
        original_task_id=original_task_id,
    )
