"""Upload and validate import templates for data maintenance."""

from __future__ import annotations

import os
import uuid

from sqlalchemy.orm import Session

from app.services.import_template_parser import ImportTemplateParseError
from app.services.import_validation import ImportValidationError
from app.services.import_validation_flow import FIRST_IMPORT_MESSAGES, run_import_validation_flow
from app.services.maintenance_approval import get_username
from app.services.maintenance_lookup import MaintenanceLookupError, get_datasource, get_fields, get_table_config
from app.utils.crypto import decrypt_password
from app.utils.security_middleware import validate_upload_file


class MaintenanceImportUploadError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def import_template_upload_action(
    db: Session,
    *,
    table_config_id: int,
    file_name: str,
    content: bytes,
    upload_dir: str,
    user,
) -> dict:
    table_config, datasource, fields = _get_context(db, table_config_id, user)
    upload_error = validate_upload_file(file_name, content=content)
    if upload_error:
        raise MaintenanceImportUploadError(upload_error, status_code=400)

    safe_name = os.path.basename(file_name)
    save_path = os.path.join(upload_dir, f"{uuid.uuid4().hex}_{safe_name}")
    with open(save_path, "wb") as file_obj:
        file_obj.write(content)

    try:
        recorded = run_import_validation_flow(
            db,
            table_config=table_config,
            datasource=datasource,
            fields=fields,
            datasource_password=decrypt_password(datasource.password_encrypted),
            file_name=file_name,
            file_path=save_path,
            upload_dir=upload_dir,
            operator_user=get_username(user),
            messages=FIRST_IMPORT_MESSAGES,
        )
    except ImportTemplateParseError as exc:
        raise MaintenanceImportUploadError(str(exc), status_code=400) from exc
    except ImportValidationError as exc:
        raise MaintenanceImportUploadError(str(exc), status_code=500) from exc

    if recorded.log.validation_status == "failed" and recorded.log.total_row_count == 0:
        return recorded.to_response(include_warnings_list=True, error_limit=None)
    return recorded.to_response(include_warnings_list=True, include_ai_warnings=True)


def _get_context(db: Session, table_config_id: int, user):
    try:
        table_config = get_table_config(db, table_config_id, user, action="import")
        datasource = get_datasource(db, table_config.datasource_id)
        fields = get_fields(db, table_config.id)
        return table_config, datasource, fields
    except MaintenanceLookupError as exc:
        raise MaintenanceImportUploadError(str(exc), status_code=exc.status_code) from exc
