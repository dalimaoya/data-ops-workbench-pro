"""PostgreSQL-compatible table structure inspection for DB manager."""

from __future__ import annotations

from app.models import DatasourceConfig
from app.services.db_manager_core import get_schema_or_owner


def inspect_postgresql_structure(cursor, datasource: DatasourceConfig, table_name: str) -> dict:
    schema = datasource.schema_name or "public"
    return _inspect_pg_like_structure(cursor, table_name, schema)


def inspect_kingbase_structure(cursor, datasource: DatasourceConfig, table_name: str) -> dict:
    schema = get_schema_or_owner(datasource)
    return _inspect_pg_like_structure(cursor, table_name, schema)


def _inspect_pg_like_structure(cursor, table_name: str, schema: str) -> dict:
    columns = []
    primary_keys = []
    indexes = []

    cursor.execute(
        """SELECT c.column_name, c.data_type, c.is_nullable, c.column_default,
                  col_description((table_schema||'.'||table_name)::regclass, c.ordinal_position) as col_comment
           FROM information_schema.columns c
           WHERE c.table_schema = %s AND c.table_name = %s
           ORDER BY c.ordinal_position""",
        (schema, table_name),
    )
    for row in cursor.fetchall():
        columns.append({
            "name": row[0],
            "type": row[1],
            "is_nullable": row[2] == "YES",
            "default_value": row[3],
            "comment": row[4] if len(row) > 4 else None,
        })

    cursor.execute(
        """SELECT kcu.column_name
           FROM information_schema.table_constraints tc
           JOIN information_schema.key_column_usage kcu
             ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
           WHERE tc.table_schema = %s AND tc.table_name = %s AND tc.constraint_type = 'PRIMARY KEY'""",
        (schema, table_name),
    )
    primary_keys = [r[0] for r in cursor.fetchall()]
    for col in columns:
        col["is_primary_key"] = col["name"] in primary_keys

    cursor.execute(f"SELECT obj_description('{schema}.{table_name}'::regclass)")
    cr = cursor.fetchone()
    table_comment = cr[0] if cr else None

    return {
        "table_name": table_name,
        "table_comment": table_comment,
        "columns": columns,
        "primary_keys": primary_keys,
        "indexes": indexes,
    }
