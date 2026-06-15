"""SQL Server table structure inspection for DB manager."""

from __future__ import annotations

from typing import Any, Dict

from app.models import DatasourceConfig
from app.services.db_manager_core import get_schema_or_owner


def inspect_sqlserver_structure(cursor, datasource: DatasourceConfig, table_name: str) -> dict:
    columns = []
    primary_keys = []
    indexes = []
    schema = get_schema_or_owner(datasource)

    cursor.execute("""
        SELECT c.COLUMN_NAME, c.DATA_TYPE, c.IS_NULLABLE, c.COLUMN_DEFAULT
        FROM INFORMATION_SCHEMA.COLUMNS c
        WHERE c.TABLE_SCHEMA = ? AND c.TABLE_NAME = ?
        ORDER BY c.ORDINAL_POSITION
    """, (schema, table_name))
    for row in cursor.fetchall():
        columns.append({
            "name": row[0],
            "type": row[1],
            "is_nullable": row[2] == "YES",
            "default_value": row[3],
            "is_primary_key": False,
        })

    cursor.execute("""
        SELECT kcu.COLUMN_NAME
        FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
        JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
          ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
        WHERE tc.TABLE_SCHEMA = ? AND tc.TABLE_NAME = ? AND tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
    """, (schema, table_name))
    primary_keys = [r[0] for r in cursor.fetchall()]
    for col in columns:
        col["is_primary_key"] = col["name"] in primary_keys

    cursor.execute("""
        SELECT i.name, i.is_unique, i.is_primary_key, c.name
        FROM sys.indexes i
        JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
        JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
        JOIN sys.tables t ON i.object_id = t.object_id
        JOIN sys.schemas s ON t.schema_id = s.schema_id
        WHERE s.name = ? AND t.name = ?
        ORDER BY i.name, ic.key_ordinal
    """, (schema, table_name))
    idx_map_ss: Dict[str, Any] = {}
    for row in cursor.fetchall():
        idx_name = row[0]
        if idx_name not in idx_map_ss:
            idx_map_ss[idx_name] = {"name": idx_name, "unique": bool(row[1]), "is_primary": bool(row[2]), "columns": []}
        idx_map_ss[idx_name]["columns"].append(row[3])
    indexes = list(idx_map_ss.values())

    cursor.execute("""
        SELECT CAST(ep.value AS NVARCHAR(MAX))
        FROM sys.tables t
        JOIN sys.schemas s ON s.schema_id = t.schema_id
        LEFT JOIN sys.extended_properties ep
          ON ep.major_id = t.object_id AND ep.minor_id = 0 AND ep.name = 'MS_Description'
        WHERE s.name = ? AND t.name = ?
    """, (schema, table_name))
    cr = cursor.fetchone()
    table_comment = cr[0] if cr else None

    return {
        "table_name": table_name,
        "table_comment": table_comment,
        "columns": columns,
        "primary_keys": primary_keys,
        "indexes": indexes,
    }
