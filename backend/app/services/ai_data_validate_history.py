"""Historical data sampling for AI-assisted validation."""

from __future__ import annotations

from typing import Any

from app.models import DatasourceConfig, FieldConfig, TableConfig
from app.services.db_ops import qualified_table, quote_col
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, ssh_config_from_ds


def sample_historical_data(
    datasource: DatasourceConfig,
    table_config: TableConfig,
    fields: list[FieldConfig],
    sample_size: int,
) -> list[dict[str, Any]]:
    """Sample historical data from the remote business table."""
    password = decrypt_password(datasource.password_encrypted)
    conn = _connect(
        db_type=datasource.db_type,
        host=datasource.host,
        port=datasource.port,
        user=datasource.username,
        password=password,
        database=table_config.db_name,
        schema=table_config.schema_name,
        charset=datasource.charset or "utf8",
        timeout=datasource.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(datasource),
    )
    try:
        cursor = conn.cursor()
        column_names = [field.field_name for field in fields]
        columns_sql = ", ".join(quote_col(datasource.db_type, column_name) for column_name in column_names)
        table_sql = qualified_table(
            datasource.db_type,
            table_config.table_name,
            table_config.schema_name or datasource.schema_name,
        )

        if datasource.db_type == "sqlserver":
            cursor.execute(f"SELECT TOP {sample_size} {columns_sql} FROM {table_sql}")
        elif datasource.db_type in ("oracle", "dm"):
            cursor.execute(f"SELECT {columns_sql} FROM {table_sql} WHERE ROWNUM <= {sample_size}")
        else:
            cursor.execute(f"SELECT {columns_sql} FROM {table_sql} LIMIT {sample_size}")

        rows = cursor.fetchall()
        result = []
        for row in rows:
            item = {}
            for idx, column_name in enumerate(column_names):
                item[column_name] = str(row[idx]) if row[idx] is not None else None
            result.append(item)
        return result
    except Exception:
        return []
    finally:
        conn.close()
