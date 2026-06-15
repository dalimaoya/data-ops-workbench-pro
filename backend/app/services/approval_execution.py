"""Execute approved write operations without depending on router handlers."""

from __future__ import annotations

import json
import os

from sqlalchemy.orm import Session

from app.database import DATA_DIR
from app.i18n import t
from app.models import (
    ApprovalRequest,
    DatasourceConfig,
    FieldConfig,
    ImportTaskLog,
    SystemSetting,
    TableConfig,
    UserAccount,
)
from app.services.import_validation import validate_row_data
from app.services.import_writeback import (
    ImportWritebackDiffNotFound,
    ImportWritebackError,
    ImportWritebackNoData,
    execute_import_writeback,
)
from app.services.online_write_ops import (
    OnlineWriteError,
    execute_batch_insert,
    execute_delete_rows,
    execute_inline_insert,
    execute_inline_update,
)
from app.services.maintenance_lookup import MaintenanceLookupError, get_table_config as get_maintenance_table_config
from app.utils.crypto import decrypt_password


class ApprovalExecutionError(RuntimeError):
    """Raised when an approved request cannot be replayed safely."""

    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def execute_approved_operation(db: Session, *, approval: ApprovalRequest) -> dict:
    """Replay an approved operation using the original requester's scope."""
    requester = _get_requester(db, approval.requested_by)
    try:
        if approval.request_type == "writeback":
            return _execute_import_writeback(db, approval=approval, requester=requester)

        if approval.request_type not in {"delete", "batch_insert", "inline_update", "inline_insert"}:
            raise ApprovalExecutionError(t("approval.unknown_type", type=approval.request_type), 400)

        payload = _parse_payload(approval.request_data_json)
        table_config = _get_table_config(
            db,
            approval.table_config_id,
            requester,
            action=approval_action_for_request_type(approval.request_type),
        )
        datasource = _get_datasource(db, table_config.datasource_id)
        fields = _get_fields(db, table_config.id)
        datasource_password = decrypt_password(datasource.password_encrypted)
        primary_key_fields = _get_primary_key_fields(table_config)

        if approval.request_type == "delete":
            return _execute_delete(
                db,
                table_config=table_config,
                datasource=datasource,
                fields=fields,
                datasource_password=datasource_password,
                payload=payload,
                primary_key_fields=primary_key_fields,
                requester=requester,
            )
        if approval.request_type == "batch_insert":
            return _execute_batch_insert(
                db,
                table_config=table_config,
                datasource=datasource,
                fields=fields,
                datasource_password=datasource_password,
                payload=payload,
                primary_key_fields=primary_key_fields,
                requester=requester,
            )
        if approval.request_type == "inline_update":
            return _execute_inline_update(
                db,
                table_config=table_config,
                datasource=datasource,
                fields=fields,
                datasource_password=datasource_password,
                payload=payload,
                primary_key_fields=primary_key_fields,
                requester=requester,
            )
        if approval.request_type == "inline_insert":
            return _execute_inline_insert(
                db,
                table_config=table_config,
                datasource=datasource,
                fields=fields,
                datasource_password=datasource_password,
                payload=payload,
                primary_key_fields=primary_key_fields,
                requester=requester,
            )

        raise ApprovalExecutionError(t("approval.unknown_type", type=approval.request_type), 400)
    except ApprovalExecutionError:
        raise
    except ImportWritebackDiffNotFound as exc:
        raise ApprovalExecutionError(str(exc), 404) from exc
    except ImportWritebackNoData as exc:
        raise ApprovalExecutionError(str(exc), 400) from exc
    except (ImportWritebackError, OnlineWriteError) as exc:
        raise ApprovalExecutionError(str(exc), 500) from exc


def _execute_import_writeback(db: Session, *, approval: ApprovalRequest, requester: UserAccount) -> dict:
    if not approval.import_task_id:
        raise ApprovalExecutionError(t("data_maintenance.import_task_not_found"), 404)
    task = db.query(ImportTaskLog).filter(ImportTaskLog.id == approval.import_task_id).first()
    if not task:
        raise ApprovalExecutionError(t("data_maintenance.import_task_not_found"), 404)
    if task.table_config_id != approval.table_config_id:
        raise ApprovalExecutionError(t("data_maintenance.table_not_found"), 400)
    if task.import_status not in ("validated",):
        raise ApprovalExecutionError(
            t("data_maintenance.import_status_not_allow_writeback", status=task.import_status),
            400,
        )
    if task.validation_status == "failed":
        raise ApprovalExecutionError(t("data_maintenance.all_validation_failed"), 400)

    table_config = _get_table_config(db, task.table_config_id, requester, action="writeback")
    datasource = _get_datasource(db, table_config.datasource_id)
    fields = _get_fields(db, table_config.id)
    result = execute_import_writeback(
        db,
        task=task,
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=decrypt_password(datasource.password_encrypted),
        diff_file_path=os.path.join(DATA_DIR, "uploads", f"diff_{task.id}.json"),
        operator_user=requester.username,
    )
    return result.to_response()


def _execute_delete(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    payload: dict,
    primary_key_fields: list[str],
    requester: UserAccount,
) -> dict:
    if not table_config.allow_delete_rows:
        raise ApprovalExecutionError(t("data_maintenance.delete_not_enabled"), 403)
    pk_values = payload.get("pk_values") or []
    if not pk_values:
        raise ApprovalExecutionError(t("data_maintenance.no_rows_selected"), 400)
    result = execute_delete_rows(
        db,
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=datasource_password,
        pk_values=pk_values,
        primary_key_fields=primary_key_fields,
        operator_user=requester.username,
    )
    return result.to_response()


def _execute_batch_insert(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    payload: dict,
    primary_key_fields: list[str],
    requester: UserAccount,
) -> dict:
    if not table_config.allow_insert_rows:
        raise ApprovalExecutionError(t("data_maintenance.insert_not_enabled"), 403)
    rows = _prepare_batch_insert_rows(db, fields, primary_key_fields, payload.get("rows") or [])
    result = execute_batch_insert(
        db,
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=datasource_password,
        rows=rows,
        primary_key_fields=primary_key_fields,
        operator_user=requester.username,
    )
    return result.to_response()


def _execute_inline_update(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    payload: dict,
    primary_key_fields: list[str],
    requester: UserAccount,
) -> dict:
    changes = payload.get("changes") or []
    if not changes:
        raise ApprovalExecutionError(t("data_maintenance.no_changes"), 400)
    result = execute_inline_update(
        db,
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=datasource_password,
        changes=changes,
        primary_key_fields=primary_key_fields,
        operator_user=requester.username,
        user_role=requester.role,
    )
    return result.to_response()


def _execute_inline_insert(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    payload: dict,
    primary_key_fields: list[str],
    requester: UserAccount,
) -> dict:
    if not table_config.allow_insert_rows:
        raise ApprovalExecutionError(t("data_maintenance.insert_not_enabled"), 403)
    row_data = payload.get("row_data") or {}
    if not row_data:
        raise ApprovalExecutionError(t("data_maintenance.no_data"), 400)
    _validate_primary_key_values(row_data, primary_key_fields)
    result = execute_inline_insert(
        db,
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=datasource_password,
        row_data=row_data,
        primary_key_fields=primary_key_fields,
        operator_user=requester.username,
    )
    return result.to_response()


def _get_requester(db: Session, username: str) -> UserAccount:
    requester = db.query(UserAccount).filter(UserAccount.username == username).first()
    if not requester:
        raise ApprovalExecutionError(t("user.not_found"), 404)
    return requester


def approval_action_for_request_type(request_type: str) -> str:
    if request_type == "writeback":
        return "writeback"
    if request_type in {"delete", "batch_insert", "inline_update", "inline_insert"}:
        return "edit"
    raise ApprovalExecutionError(t("approval.unknown_type", type=request_type), 400)


def _get_table_config(db: Session, table_config_id: int, requester: UserAccount, *, action: str) -> TableConfig:
    try:
        return get_maintenance_table_config(db, table_config_id, requester, action=action)
    except MaintenanceLookupError as exc:
        raise ApprovalExecutionError(str(exc), exc.status_code) from exc


def _get_datasource(db: Session, datasource_id: int) -> DatasourceConfig:
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == datasource_id,
        DatasourceConfig.is_deleted == 0,
    ).first()
    if not datasource:
        raise ApprovalExecutionError(t("data_maintenance.datasource_not_found"), 404)
    return datasource


def _get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no).all()


def _get_primary_key_fields(table_config: TableConfig) -> list[str]:
    return [field.strip() for field in table_config.primary_key_fields.split(",") if field.strip()]


def _parse_payload(request_data_json: str | None) -> dict:
    if not request_data_json:
        return {}
    try:
        payload = json.loads(request_data_json)
    except json.JSONDecodeError as exc:
        raise ApprovalExecutionError(str(exc), 400) from exc
    return payload if isinstance(payload, dict) else {}


def _validate_primary_key_values(row_data: dict, primary_key_fields: list[str]) -> None:
    for primary_key in primary_key_fields:
        value = row_data.get(primary_key)
        if not value or str(value).strip() == "":
            raise ApprovalExecutionError(t("data_maintenance.pk_field_required", field=primary_key), 400)


def _prepare_batch_insert_rows(
    db: Session,
    fields: list[FieldConfig],
    primary_key_fields: list[str],
    rows: list[dict],
) -> list[dict]:
    if not rows:
        raise ApprovalExecutionError(t("data_maintenance.no_data"), 400)

    valid_rows = [
        row
        for row in rows
        if any(value is not None and str(value).strip() != "" for value in row.values())
    ]
    if not valid_rows:
        raise ApprovalExecutionError(t("data_maintenance.all_rows_empty"), 400)

    for row_idx, row_data in enumerate(valid_rows):
        for primary_key in primary_key_fields:
            value = row_data.get(primary_key)
            if not value or str(value).strip() == "":
                field = next((item for item in fields if item.field_name == primary_key), None)
                field_label = field.field_alias if field and field.field_alias else primary_key
                raise ApprovalExecutionError(
                    t("data_maintenance.batch_pk_required", row=row_idx + 1, field=field_label),
                    400,
                )

    cleaning_rules = None
    try:
        row = db.query(SystemSetting).filter(SystemSetting.setting_key == "cleaning_rules").first()
        if row:
            cleaning_rules = json.loads(row.setting_value)
    except Exception:
        cleaning_rules = None

    field_name_map = {field.field_name: field for field in fields}
    all_errors: list[dict] = []
    for row_idx, row_data in enumerate(valid_rows):
        cleaned, row_errors, _ = validate_row_data(
            row_data,
            fields,
            field_name_map,
            cleaning_rules=cleaning_rules,
            format_map=None,
            row_idx=row_idx + 1,
        )
        valid_rows[row_idx] = cleaned
        all_errors.extend(row_errors)

    if all_errors:
        error_message = "; ".join(error["message"] for error in all_errors[:5])
        if len(all_errors) > 5:
            error_message += f" ...共{len(all_errors)}个错误"
        raise ApprovalExecutionError(error_message, 400)
    return valid_rows
