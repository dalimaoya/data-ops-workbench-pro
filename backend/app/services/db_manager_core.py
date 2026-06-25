"""Common DB-manager helpers shared by plugin routes and services."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import DatasourceConfig
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, ssh_config_from_ds
from app.i18n import t


class DBManagerError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def get_datasource_or_error(db: Session, datasource_id: int) -> DatasourceConfig:
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == datasource_id,
        DatasourceConfig.is_deleted == 0,
    ).first()
    if not datasource:
        raise DBManagerError(t("db_manager.datasource_not_found"), status_code=404)
    return datasource


def connect_datasource(datasource: DatasourceConfig):
    password = decrypt_password(datasource.password_encrypted)
    return _connect(
        datasource.db_type,
        datasource.host,
        datasource.port,
        datasource.username,
        password,
        datasource.database_name,
        datasource.schema_name,
        datasource.charset or "utf8",
        ssh=ssh_config_from_ds(datasource),
    )


def quote_identifier(name: str, db_type: str) -> str:
    if db_type == "mysql":
        return f"`{name}`"
    if db_type == "sqlserver":
        return f"[{name}]"
    return f'"{name}"'


def get_schema_or_owner(datasource: DatasourceConfig) -> str:
    if datasource.db_type in ("oracle", "dm"):
        return (datasource.schema_name or datasource.username or "").upper()
    if datasource.db_type in ("kingbase", "postgresql"):
        return datasource.schema_name or "public"
    if datasource.db_type == "sqlserver":
        return datasource.schema_name or "dbo"
    return ""
