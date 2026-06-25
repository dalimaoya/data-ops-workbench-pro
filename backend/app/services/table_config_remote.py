"""Remote database access helpers for managed table configuration."""

from __future__ import annotations

from fastapi import HTTPException

from app.i18n import t
from app.models import DatasourceConfig
from app.schemas.table_config import RemoteTableInfo, RemoteTablesResponse, SampleDataResponse
from app.utils.crypto import decrypt_password
from app.utils.remote_db import fetch_sample_data, list_columns, list_tables, ssh_config_from_ds


def get_remote_table_list(
    ds: DatasourceConfig,
    *,
    ds_id: int,
    db_name: str | None = None,
    schema_name: str | None = None,
) -> RemoteTablesResponse:
    """Return remote table list for a datasource."""
    pwd = decrypt_password(ds.password_encrypted)
    use_db = db_name or ds.database_name
    use_schema = schema_name or ds.schema_name
    try:
        tables = list_tables(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            database=use_db, schema=use_schema,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        raise HTTPException(400, t("table_config.datasource_connect_failed", error=str(e)))
    return RemoteTablesResponse(
        datasource_id=ds_id,
        db_name=use_db,
        schema_name=use_schema,
        tables=[RemoteTableInfo(table_name=t["table_name"], table_comment=t.get("table_comment")) for t in tables],
    )


def preview_remote_table_columns(
    ds: DatasourceConfig,
    *,
    table_name: str,
    db_name: str | None = None,
    schema_name: str | None = None,
    sample_limit: int = 5,
) -> dict:
    """Return remote columns and sample data for the create wizard."""
    pwd = decrypt_password(ds.password_encrypted)
    use_db = db_name or ds.database_name
    use_schema = schema_name or ds.schema_name
    try:
        columns = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        raise HTTPException(400, t("table_config.datasource_connect_failed", error=str(e)))
    try:
        col_names, sample_rows = fetch_sample_data(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
            limit=sample_limit,
        )
    except Exception:
        col_names, sample_rows = [], []

    normalized_columns = []
    for c in columns:
        normalized_columns.append({
            "column_name": c.get("field_name") or c.get("column_name", ""),
            "data_type": c.get("db_data_type") or c.get("data_type", ""),
            "column_type": c.get("db_data_type") or c.get("column_type", ""),
            "is_nullable": c.get("is_nullable", True),
            "column_default": c.get("column_default"),
            "ordinal_position": c.get("ordinal_position", 0),
            "is_primary_key": c.get("is_primary_key", False),
            "column_comment": c.get("column_comment"),
        })
    return {
        "columns": normalized_columns,
        "sample_columns": col_names,
        "sample_rows": sample_rows,
    }


def fetch_table_sample_data(ds: DatasourceConfig, row: object, *, limit: int) -> SampleDataResponse:
    """Return sample rows for a managed table."""
    pwd = decrypt_password(ds.password_encrypted)
    try:
        columns, rows = fetch_sample_data(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=row.table_name,
            database=row.db_name, schema=row.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(500, t("table_config.fetch_sample_failed", error=str(e)))
    return SampleDataResponse(columns=columns, rows=rows, total=len(rows))
