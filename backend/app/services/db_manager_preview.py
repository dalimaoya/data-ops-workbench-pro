"""Table data preview operations for the DB manager plugin."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.models import DatasourceConfig
from app.services.db_manager_core import DBManagerError, connect_datasource, quote_identifier
from app.i18n import t


def preview_db_manager_table_data(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    limit: int,
    offset: int,
    order_by: Optional[str],
    order_dir: str,
) -> dict:
    order_dir = order_dir.upper()
    if order_dir not in ("ASC", "DESC"):
        order_dir = "ASC"

    q = quote_identifier
    tbl = q(table_name, datasource.db_type)

    order_clause = ""
    if order_by:
        order_clause = f" ORDER BY {q(order_by, datasource.db_type)} {order_dir}"

    if datasource.db_type in ("mysql", "postgresql", "kingbase", "sqlite"):
        sql = f"SELECT * FROM {tbl}{order_clause} LIMIT {limit} OFFSET {offset}"
    elif datasource.db_type == "sqlserver":
        if order_clause:
            sql = f"SELECT * FROM {tbl}{order_clause} OFFSET {offset} ROWS FETCH NEXT {limit} ROWS ONLY"
        else:
            sql = f"SELECT TOP {limit} * FROM {tbl}"
    elif datasource.db_type in ("oracle", "dm"):
        if order_clause:
            sql = f"SELECT * FROM (SELECT t.*, ROWNUM rn FROM {tbl} t{order_clause}) WHERE rn > {offset} AND rn <= {offset + limit}"
        else:
            sql = f"SELECT * FROM {tbl} WHERE ROWNUM <= {offset + limit}"
    else:
        sql = f"SELECT * FROM {tbl}{order_clause} LIMIT {limit} OFFSET {offset}"

    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        col_names = [desc[0] for desc in cursor.description] if cursor.description else []
        rows = []
        for row in cursor.fetchall():
            row_dict = {}
            for i, val in enumerate(row):
                if isinstance(val, datetime):
                    row_dict[col_names[i]] = val.isoformat()
                elif isinstance(val, bytes):
                    row_dict[col_names[i]] = f"<binary {len(val)} bytes>"
                else:
                    row_dict[col_names[i]] = val
            rows.append(row_dict)

        total_estimate = None
        try:
            if datasource.db_type == "mysql":
                cursor.execute(
                    f"SELECT TABLE_ROWS FROM information_schema.TABLES "
                    f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{table_name}'"
                )
                r = cursor.fetchone()
                total_estimate = r[0] if r else None
            elif datasource.db_type in ("postgresql", "kingbase"):
                cursor.execute(f"SELECT reltuples::bigint FROM pg_class WHERE relname = '{table_name}'")
                r = cursor.fetchone()
                total_estimate = r[0] if r and r[0] >= 0 else None
            elif datasource.db_type == "sqlite":
                cursor.execute(f"SELECT COUNT(*) FROM {tbl}")
                r = cursor.fetchone()
                total_estimate = r[0] if r else None
        except Exception:
            pass

        return {
            "columns": col_names,
            "rows": rows,
            "total_estimate": total_estimate,
            "limit": limit,
            "offset": offset,
        }
    except Exception as exc:
        raise DBManagerError(t("db_manager.query_failed", err=str(exc)), status_code=500)
    finally:
        conn.close()
