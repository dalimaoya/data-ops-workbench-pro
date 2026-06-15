"""SQL builders for DB manager index-level DDL."""

from __future__ import annotations

from typing import Sequence

from app.models import DatasourceConfig
from app.services.db_manager_core import quote_identifier


def build_create_index_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    index_name: str,
    columns: Sequence[str],
    unique: bool,
) -> dict:
    q = quote_identifier
    unique_kw = "UNIQUE " if unique else ""
    col_list = ", ".join(q(column, datasource.db_type) for column in columns)
    sql = f"CREATE {unique_kw}INDEX {q(index_name, datasource.db_type)} ON {q(table_name, datasource.db_type)} ({col_list});"
    return {"sql": sql, "column_list": col_list}


def build_drop_index_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    index_name: str,
) -> str:
    q = quote_identifier
    if datasource.db_type == "mysql":
        return f"DROP INDEX {q(index_name, datasource.db_type)} ON {q(table_name, datasource.db_type)};"
    if datasource.db_type == "postgresql":
        return f"DROP INDEX {q(index_name, datasource.db_type)};"
    if datasource.db_type == "sqlserver":
        return f"DROP INDEX {q(index_name, datasource.db_type)} ON {q(table_name, datasource.db_type)};"
    return f"DROP INDEX {q(index_name, datasource.db_type)};"
