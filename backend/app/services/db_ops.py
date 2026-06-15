"""Shared helpers for cross-database table and SQL operations."""

from __future__ import annotations

import re
from typing import Optional, Sequence


def qualified_table(db_type: str, table_name: str, schema: Optional[str]) -> str:
    if db_type in ("postgresql", "kingbase"):
        return f'"{schema or "public"}"."{table_name}"'
    if db_type == "sqlserver":
        return f'[{schema or "dbo"}].[{table_name}]'
    if db_type in ("oracle", "dm"):
        return f'"{table_name.upper()}"'
    return f"`{table_name}`"


def quote_col(db_type: str, col: str) -> str:
    if db_type == "sqlserver":
        return f"[{col}]"
    if db_type in ("mysql", "sqlite"):
        return f"`{col}`"
    if db_type in ("oracle", "dm"):
        return f'"{col.upper()}"'
    return f'"{col}"'


def placeholder(db_type: str) -> str:
    """Internal placeholder token; exec_sql converts it for each DB driver."""
    return "%s"


def exec_sql(cur, db_type: str, sql: str, params: Sequence[object]) -> None:
    if db_type == "oracle":
        idx = [0]

        def _repl(_m):
            idx[0] += 1
            return f":{idx[0]}"

        converted = re.sub(r"%s", lambda m: _repl(m), sql)
        cur.execute(converted, list(params))
    elif db_type in ("sqlserver", "dm", "sqlite"):
        cur.execute(sql.replace("%s", "?"), list(params))
    else:
        cur.execute(sql, list(params))


def cast_to_text(db_type: str, col_expr: str) -> str:
    if db_type == "sqlserver":
        return f"CAST({col_expr} AS NVARCHAR(MAX))"
    if db_type in ("postgresql", "kingbase"):
        return f"CAST({col_expr} AS TEXT)"
    if db_type in ("oracle", "dm"):
        return f"TO_CHAR({col_expr})"
    if db_type == "sqlite":
        return f"CAST({col_expr} AS TEXT)"
    return f"CAST({col_expr} AS CHAR)"


def create_copy_table(cur, db_type: str, source_qt: str, target_table: str, schema: Optional[str]) -> None:
    target_qt = qualified_table(db_type, target_table, schema)
    if db_type == "sqlserver":
        cur.execute(f"SELECT * INTO {target_qt} FROM {source_qt}")
    else:
        cur.execute(f"CREATE TABLE {target_qt} AS SELECT * FROM {source_qt}")


def drop_table_if_exists(cur, db_type: str, target_table: str, schema: Optional[str]) -> None:
    target_qt = qualified_table(db_type, target_table, schema)
    if db_type == "sqlserver":
        sch = schema or "dbo"
        cur.execute(f"IF OBJECT_ID(N'[{sch}].[{target_table}]', N'U') IS NOT NULL DROP TABLE {target_qt}")
    elif db_type in ("oracle", "dm"):
        try:
            cur.execute(f"DROP TABLE {target_qt}")
        except Exception:
            pass
    else:
        cur.execute(f"DROP TABLE IF EXISTS {target_qt}")


def drop_qualified_table_if_exists(cur, db_type: str, table_qt: str) -> None:
    if db_type == "sqlserver":
        cur.execute(f"IF OBJECT_ID(N'{table_qt}', N'U') IS NOT NULL DROP TABLE {table_qt}")
    elif db_type in ("oracle", "dm"):
        try:
            cur.execute(f"DROP TABLE {table_qt}")
        except Exception:
            pass
    else:
        cur.execute(f"DROP TABLE IF EXISTS {table_qt}")


def delete_all(cur, table_qt: str) -> None:
    cur.execute(f"DELETE FROM {table_qt}")


def count_rows(cur, table_qt: str) -> int:
    cur.execute(f"SELECT COUNT(*) FROM {table_qt}")
    row = cur.fetchone()
    return int(row[0] or 0)


def sample_select_sql(db_type: str, col_sql: str, table_qt: str, sample_size: int) -> str:
    if db_type == "sqlserver":
        return f"SELECT TOP {sample_size} {col_sql} FROM {table_qt}"
    if db_type in ("oracle", "dm"):
        return f"SELECT {col_sql} FROM {table_qt} WHERE ROWNUM <= {sample_size}"
    return f"SELECT {col_sql} FROM {table_qt} LIMIT {sample_size}"
