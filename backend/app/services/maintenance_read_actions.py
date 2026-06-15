"""Read-only data maintenance actions."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.services.data_read import (
    DataReadError,
    DataReadInputError,
    browse_managed_table,
    get_max_primary_key,
)
from app.services.maintenance_lookup import MaintenanceLookupError, get_datasource, get_fields, get_table_config
from app.services.project_context import resolve_project_id
from app.services.project_permissions import resolve_resource_actions
from app.utils.crypto import decrypt_password
from app.utils.security_middleware import sanitize_dict


class MaintenanceReadActionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def get_max_primary_key_action(db: Session, *, table_config_id: int, user) -> dict:
    table_config, datasource, fields = _get_context(db, table_config_id, user)
    return {"max_value": get_max_primary_key(
        table_config=table_config,
        datasource=datasource,
        fields=fields,
        datasource_password=decrypt_password(datasource.password_encrypted),
    )}


def browse_table_data_action(
    db: Session,
    *,
    table_config_id: int,
    keyword: Optional[str],
    field_filters: Optional[str],
    structured_filters: Optional[str],
    page: int,
    page_size: int,
    user,
) -> dict:
    table_config, datasource, fields = _get_context(db, table_config_id, user)
    try:
        result = browse_managed_table(
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            keyword=keyword,
            field_filters=field_filters,
            structured_filters=structured_filters,
            page=page,
            page_size=page_size,
            user_role=user.role if user else "readonly",
        )
        response = result.to_response()
        response["rows"] = sanitize_dict(response["rows"])
        project_id = table_config.project_id or resolve_project_id(db, None)
        response["effective_actions"] = resolve_resource_actions(
            db,
            user=user,
            project_id=project_id,
            resource_type="table_config",
            resource_id=table_config.id,
        )
        return response
    except DataReadInputError as exc:
        raise MaintenanceReadActionError(str(exc), status_code=400) from exc
    except DataReadError as exc:
        raise MaintenanceReadActionError(str(exc)) from exc


def _get_context(db: Session, table_config_id: int, user):
    try:
        table_config = get_table_config(db, table_config_id, user)
        datasource = get_datasource(db, table_config.datasource_id)
        fields = get_fields(db, table_config.id)
        return table_config, datasource, fields
    except MaintenanceLookupError as exc:
        raise MaintenanceReadActionError(str(exc), status_code=exc.status_code) from exc
