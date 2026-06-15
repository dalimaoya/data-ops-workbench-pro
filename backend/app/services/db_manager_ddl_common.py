"""Shared helpers for DB manager DDL services."""

from __future__ import annotations

from typing import Sequence


def sql_string_literal(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def format_default(default_value: str) -> str:
    if default_value.upper() in ("NULL", "CURRENT_TIMESTAMP", "NOW()") or default_value.replace(".", "").replace("-", "").isdigit():
        return default_value
    return sql_string_literal(default_value)


def join_sql(sql: str, extra_sqls: Sequence[str]) -> str:
    if extra_sqls:
        return sql + "\n" + "\n".join(extra_sqls)
    return sql
