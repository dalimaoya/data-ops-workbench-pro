"""SQL builders for DB manager table-level DDL."""

from __future__ import annotations

from typing import Optional, Sequence

from app.models import DatasourceConfig
from app.services.db_manager_core import DBManagerError, quote_identifier
from app.services.db_manager_ddl_common import format_default, join_sql, sql_string_literal
from app.i18n import t


def build_create_table_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    columns: Sequence[object],
    comment: Optional[str],
) -> dict:
    q = quote_identifier
    col_names = [col.name.strip().lower() for col in columns]
    dupes = [name for name in set(col_names) if col_names.count(name) > 1]
    if dupes:
        raise DBManagerError(t("db_manager.duplicate_column_names", dupes=', '.join(dupes)), status_code=400)

    col_defs = []
    pk_cols = []
    for col in columns:
        parts = [f"  {q(col.name, datasource.db_type)} {col.type}"]
        if not col.is_nullable:
            parts.append("NOT NULL")
        if col.default_value is not None and col.default_value != "":
            parts.append(f"DEFAULT {format_default(col.default_value)}")
        if col.comment and datasource.db_type == "mysql":
            parts.append(f"COMMENT {sql_string_literal(col.comment)}")
        col_defs.append(" ".join(parts))
        if col.is_primary_key:
            pk_cols.append(q(col.name, datasource.db_type))

    if pk_cols:
        col_defs.append(f"  PRIMARY KEY ({', '.join(pk_cols)})")

    tbl_q = q(table_name, datasource.db_type)
    sql = f"CREATE TABLE {tbl_q} (\n" + ",\n".join(col_defs) + "\n)"
    if datasource.db_type == "mysql" and comment:
        sql += f" COMMENT={sql_string_literal(comment)}"
    sql += ";"

    comment_sqls = []
    if datasource.db_type == "postgresql":
        if comment:
            comment_sqls.append(f"COMMENT ON TABLE {tbl_q} IS {sql_string_literal(comment)};")
        for col in columns:
            if col.comment:
                comment_sqls.append(f"COMMENT ON COLUMN {tbl_q}.{q(col.name, datasource.db_type)} IS {sql_string_literal(col.comment)};")

    return {
        "sql": sql,
        "comment_sqls": comment_sqls,
        "full_sql": join_sql(sql, comment_sqls),
    }


def build_drop_table_sql(datasource: DatasourceConfig, table_name: str) -> str:
    return f"DROP TABLE {quote_identifier(table_name, datasource.db_type)};"


def build_rename_table_sql(datasource: DatasourceConfig, *, old_name: str, new_name: str) -> str:
    q = quote_identifier
    old_q = q(old_name, datasource.db_type)
    new_q = q(new_name, datasource.db_type)
    if datasource.db_type == "mysql":
        return f"RENAME TABLE {old_q} TO {new_q};"
    if datasource.db_type == "sqlserver":
        return f"EXEC sp_rename '{old_name}', '{new_name}';"
    return f"ALTER TABLE {old_q} RENAME TO {new_q};"


def build_update_table_comment_sql(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    comment: str,
) -> dict:
    q = quote_identifier
    comment_literal = sql_string_literal(comment)
    if datasource.db_type == "mysql":
        return {
            "supported": True,
            "sql": f"ALTER TABLE {q(table_name, datasource.db_type)} COMMENT={comment_literal};",
        }
    if datasource.db_type in ("postgresql", "kingbase"):
        return {
            "supported": True,
            "sql": f"COMMENT ON TABLE {q(table_name, datasource.db_type)} IS {comment_literal};",
        }
    if datasource.db_type in ("oracle", "dm"):
        return {
            "supported": True,
            "sql": f"COMMENT ON TABLE {q(table_name, datasource.db_type)} IS {comment_literal};",
        }
    if datasource.db_type == "sqlite":
        return {
            "supported": False,
            "sql": "-- SQLite does not support table comments",
            "message": "SQLite 不支持表注释",
        }
    return {
        "supported": False,
        "sql": f"-- Comment not supported for {datasource.db_type}",
    }
