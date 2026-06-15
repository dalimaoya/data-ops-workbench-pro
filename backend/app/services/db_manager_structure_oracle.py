"""Oracle and DM table structure inspection for DB manager."""

from __future__ import annotations

from app.models import DatasourceConfig
from app.services.db_manager_core import get_schema_or_owner


def inspect_oracle_dm_structure(cursor, datasource: DatasourceConfig, table_name: str) -> dict:
    columns = []
    primary_keys = []
    indexes = []
    owner = get_schema_or_owner(datasource)
    owner_param, table_param = (":1", ":2") if datasource.db_type == "oracle" else ("?", "?")

    cursor.execute(f"""
        SELECT column_name, data_type, nullable, data_default, column_id
        FROM all_tab_columns
        WHERE owner = {owner_param} AND table_name = {table_param}
        ORDER BY column_id
    """, (owner, table_name.upper()))
    for row in cursor.fetchall():
        columns.append({
            "name": row[0],
            "type": row[1],
            "is_nullable": row[2] == "Y",
            "default_value": str(row[3]).strip() if row[3] else None,
            "is_primary_key": False,
        })

    cursor.execute(f"""
        SELECT column_name, comments
        FROM all_col_comments
        WHERE owner = {owner_param} AND table_name = {table_param}
    """, (owner, table_name.upper()))
    comment_map = {r[0]: r[1] for r in cursor.fetchall()}
    for col in columns:
        col["comment"] = comment_map.get(col["name"])

    try:
        cursor.execute(f"""
            SELECT cols.column_name
            FROM all_constraints c
            JOIN all_cons_columns cols ON cols.constraint_name = c.constraint_name AND cols.owner = c.owner
            WHERE c.owner = {owner_param} AND c.table_name = {table_param} AND c.constraint_type = 'P'
            ORDER BY cols.position
        """, (owner, table_name.upper()))
        primary_keys = [r[0] for r in cursor.fetchall()]
        for col in columns:
            col["is_primary_key"] = col["name"] in primary_keys
    except Exception:
        pass

    cursor.execute(f"""
        SELECT comments FROM all_tab_comments
        WHERE owner = {owner_param} AND table_name = {table_param}
    """, (owner, table_name.upper()))
    cr = cursor.fetchone()
    table_comment = cr[0] if cr else None

    return {
        "table_name": table_name,
        "table_comment": table_comment,
        "columns": columns,
        "primary_keys": primary_keys,
        "indexes": indexes,
    }
