"""SQL builders for DB manager column-level DDL."""

from __future__ import annotations

from typing import Optional

from app.models import DatasourceConfig
from app.services.db_manager_core import quote_identifier
from app.services.db_manager_ddl_common import format_default, join_sql, sql_string_literal


def build_add_column_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    column: object,
    after_column: Optional[str],
) -> dict:
    q = quote_identifier
    parts = [f"ADD COLUMN {q(column.name, datasource.db_type)} {column.type}"]
    if not column.is_nullable:
        parts.append("NOT NULL")
    if column.default_value is not None and column.default_value != "":
        parts.append(f"DEFAULT {format_default(column.default_value)}")
    if column.comment and datasource.db_type == "mysql":
        parts.append(f"COMMENT {sql_string_literal(column.comment)}")
    if after_column and datasource.db_type == "mysql":
        parts.append(f"AFTER {q(after_column, datasource.db_type)}")

    sql = f"ALTER TABLE {q(table_name, datasource.db_type)} {' '.join(parts)};"
    comment_sql = None
    if column.comment and datasource.db_type == "postgresql":
        comment_sql = f"COMMENT ON COLUMN {q(table_name, datasource.db_type)}.{q(column.name, datasource.db_type)} IS {sql_string_literal(column.comment)};"

    return {
        "sql": sql,
        "comment_sql": comment_sql,
        "full_sql": join_sql(sql, [comment_sql] if comment_sql else []),
    }


def build_drop_column_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    column_name: str,
) -> str:
    q = quote_identifier
    return f"ALTER TABLE {q(table_name, datasource.db_type)} DROP COLUMN {q(column_name, datasource.db_type)};"


def build_modify_column_sqls(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    column_name: str,
    new_type: Optional[str],
    new_name: Optional[str],
    new_default: Optional[str],
    new_comment: Optional[str],
) -> list[str]:
    q = quote_identifier
    sqls = []

    if datasource.db_type == "mysql":
        if new_name and new_name != column_name:
            sqls.append(
                f"ALTER TABLE {q(table_name, datasource.db_type)} CHANGE COLUMN {q(column_name, datasource.db_type)} {q(new_name, datasource.db_type)} {new_type or 'VARCHAR(255)'};"
            )
        elif new_type:
            sqls.append(f"ALTER TABLE {q(table_name, datasource.db_type)} MODIFY COLUMN {q(column_name, datasource.db_type)} {new_type};")
        if new_comment:
            col_name = new_name or column_name
            sqls.append(
                f"ALTER TABLE {q(table_name, datasource.db_type)} MODIFY COLUMN {q(col_name, datasource.db_type)} {new_type or 'VARCHAR(255)'} COMMENT {sql_string_literal(new_comment)};"
            )
    elif datasource.db_type == "postgresql":
        if new_type:
            sqls.append(f"ALTER TABLE {q(table_name, datasource.db_type)} ALTER COLUMN {q(column_name, datasource.db_type)} TYPE {new_type};")
        if new_name and new_name != column_name:
            sqls.append(f"ALTER TABLE {q(table_name, datasource.db_type)} RENAME COLUMN {q(column_name, datasource.db_type)} TO {q(new_name, datasource.db_type)};")
        if new_default is not None:
            col_name = new_name or column_name
            sqls.append(f"ALTER TABLE {q(table_name, datasource.db_type)} ALTER COLUMN {q(col_name, datasource.db_type)} SET DEFAULT {new_default};")
        if new_comment:
            col_name = new_name or column_name
            sqls.append(f"COMMENT ON COLUMN {q(table_name, datasource.db_type)}.{q(col_name, datasource.db_type)} IS {sql_string_literal(new_comment)};")

    return sqls
