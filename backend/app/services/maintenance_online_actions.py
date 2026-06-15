"""Online write action orchestration for data maintenance routes."""

from __future__ import annotations

import json
from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import SystemSetting
from app.services.import_validation import validate_row_data
from app.services.maintenance_approval import create_approval_request, get_username, needs_approval
from app.services.maintenance_lookup import MaintenanceLookupError, get_datasource, get_fields, get_table_config
from app.services.online_write_ops import (
    OnlineWriteError,
    execute_batch_insert,
    execute_clear_table,
    execute_delete_rows,
    execute_inline_insert,
    execute_inline_update,
)
from app.utils.crypto import decrypt_password


class MaintenanceOnlineActionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def execute_inline_update_action(db: Session, *, table_config_id: int, changes: list[dict], user) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    if not changes:
        raise MaintenanceOnlineActionError(t("data_maintenance.no_changes"), status_code=400)

    if needs_approval(db, user):
        return create_approval_request(
            db,
            user,
            table_config_id=table_config_id,
            request_type="inline_update",
            request_data_json=json.dumps({"changes": changes}, ensure_ascii=False),
        )

    datasource = _get_datasource(db, table_config.datasource_id)
    fields = get_fields(db, table_config.id)
    primary_key_fields = [field.strip() for field in table_config.primary_key_fields.split(",")]
    try:
        return execute_inline_update(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            changes=changes,
            primary_key_fields=primary_key_fields,
            operator_user=get_username(user),
            user_role=user.role if user else "readonly",
        ).to_response()
    except OnlineWriteError as exc:
        raise MaintenanceOnlineActionError(str(exc)) from exc


def execute_inline_insert_action(db: Session, *, table_config_id: int, row_data: dict[str, Optional[str]], user) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    if not table_config.allow_insert_rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.insert_not_enabled"), status_code=403)
    fields = get_fields(db, table_config.id)
    primary_key_fields = [field.strip() for field in table_config.primary_key_fields.split(",")]

    if not row_data:
        raise MaintenanceOnlineActionError(t("data_maintenance.no_data"), status_code=400)
    for pk_field in primary_key_fields:
        pk_value = row_data.get(pk_field)
        if not pk_value or str(pk_value).strip() == "":
            raise MaintenanceOnlineActionError(t("data_maintenance.pk_field_required", field=pk_field), status_code=400)

    if needs_approval(db, user):
        return create_approval_request(
            db,
            user,
            table_config_id=table_config_id,
            request_type="inline_insert",
            request_data_json=json.dumps({"row_data": row_data}, ensure_ascii=False),
        )

    datasource = _get_datasource(db, table_config.datasource_id)
    try:
        return execute_inline_insert(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            row_data=row_data,
            primary_key_fields=primary_key_fields,
            operator_user=get_username(user),
        ).to_response()
    except OnlineWriteError as exc:
        raise MaintenanceOnlineActionError(str(exc)) from exc


def execute_delete_rows_action(db: Session, *, table_config_id: int, pk_values: list[str], user) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    if not table_config.allow_delete_rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.delete_not_enabled"), status_code=403)
    if not pk_values:
        raise MaintenanceOnlineActionError(t("data_maintenance.no_rows_selected"), status_code=400)

    if needs_approval(db, user):
        return create_approval_request(
            db,
            user,
            table_config_id=table_config_id,
            request_type="delete",
            request_data_json=json.dumps({"pk_values": pk_values}, ensure_ascii=False),
        )

    datasource = _get_datasource(db, table_config.datasource_id)
    fields = get_fields(db, table_config.id)
    primary_key_fields = [field.strip() for field in table_config.primary_key_fields.split(",")]
    try:
        return execute_delete_rows(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            pk_values=pk_values,
            primary_key_fields=primary_key_fields,
            operator_user=get_username(user),
        ).to_response()
    except OnlineWriteError as exc:
        raise MaintenanceOnlineActionError(str(exc)) from exc


def execute_batch_insert_action(db: Session, *, table_config_id: int, rows: list[dict[str, Optional[str]]], user) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    if not table_config.allow_insert_rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.insert_not_enabled"), status_code=403)
    fields = get_fields(db, table_config.id)
    primary_key_fields = [field.strip() for field in table_config.primary_key_fields.split(",")]

    if not rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.no_data"), status_code=400)

    valid_rows = [
        row_data for row_data in rows
        if any(value is not None and str(value).strip() != "" for value in row_data.values())
    ]
    if not valid_rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.all_rows_empty"), status_code=400)

    for idx, row_data in enumerate(valid_rows):
        for pk_field in primary_key_fields:
            pk_value = row_data.get(pk_field)
            if not pk_value or str(pk_value).strip() == "":
                field_config = next((field for field in fields if field.field_name == pk_field), None)
                pk_alias = field_config.field_alias if field_config and field_config.field_alias else pk_field
                raise MaintenanceOnlineActionError(
                    t("data_maintenance.batch_pk_required", row=idx + 1, field=pk_alias),
                    status_code=400,
                )

    cleaning_rules = _load_cleaning_rules(db)
    field_name_map = {field.field_name: field for field in fields}
    all_row_errors: list[dict] = []
    for idx, row_data in enumerate(valid_rows):
        cleaned, row_errors, _ = validate_row_data(
            row_data,
            fields,
            field_name_map,
            cleaning_rules=cleaning_rules,
            format_map=None,
            row_idx=idx + 1,
        )
        valid_rows[idx] = cleaned
        all_row_errors.extend(row_errors)
    if all_row_errors:
        error_msgs = "; ".join(error["message"] for error in all_row_errors[:5])
        if len(all_row_errors) > 5:
            error_msgs += f" ...共{len(all_row_errors)}个错误"
        raise MaintenanceOnlineActionError(error_msgs, status_code=400)

    if needs_approval(db, user):
        return create_approval_request(
            db,
            user,
            table_config_id=table_config_id,
            request_type="batch_insert",
            request_data_json=json.dumps({"rows": valid_rows}, ensure_ascii=False),
        )

    datasource = _get_datasource(db, table_config.datasource_id)
    try:
        return execute_batch_insert(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            rows=valid_rows,
            primary_key_fields=primary_key_fields,
            operator_user=get_username(user),
        ).to_response()
    except OnlineWriteError as exc:
        raise MaintenanceOnlineActionError(str(exc)) from exc


def execute_clear_table_action(db: Session, *, table_config_id: int, user) -> dict:
    table_config = _get_table_config(db, table_config_id, user)
    if not table_config.allow_delete_rows:
        raise MaintenanceOnlineActionError(t("data_maintenance.delete_not_enabled"), status_code=403)
    datasource = _get_datasource(db, table_config.datasource_id)
    try:
        return execute_clear_table(
            db,
            table_config=table_config,
            datasource=datasource,
            datasource_password=decrypt_password(datasource.password_encrypted),
            operator_user=get_username(user),
        ).to_response()
    except OnlineWriteError as exc:
        raise MaintenanceOnlineActionError(str(exc)) from exc


def _get_table_config(db: Session, table_config_id: int, user):
    try:
        return get_table_config(db, table_config_id, user, action="edit")
    except MaintenanceLookupError as exc:
        raise MaintenanceOnlineActionError(str(exc), status_code=exc.status_code) from exc


def _get_datasource(db: Session, datasource_id: int):
    try:
        return get_datasource(db, datasource_id)
    except MaintenanceLookupError as exc:
        raise MaintenanceOnlineActionError(str(exc), status_code=exc.status_code) from exc


def _load_cleaning_rules(db: Session):
    try:
        row = db.query(SystemSetting).filter(SystemSetting.setting_key == "cleaning_rules").first()
        if row:
            return json.loads(row.setting_value)
    except Exception:
        pass
    return None
