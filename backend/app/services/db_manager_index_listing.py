"""Index listing operations for the DB manager plugin."""

from __future__ import annotations

from typing import Any, Dict, List

from app.models import DatasourceConfig
from app.services.db_manager_core import connect_datasource


def list_db_manager_indexes(datasource: DatasourceConfig, table_name: str) -> dict:
    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        indexes: List[Dict[str, Any]] = []

        if datasource.db_type == "mysql":
            cursor.execute(f"SHOW INDEX FROM `{table_name}`")
            idx_map: Dict[str, Any] = {}
            for row in cursor.fetchall():
                idx_name = row[2]
                if idx_name not in idx_map:
                    idx_map[idx_name] = {
                        "name": idx_name,
                        "unique": not row[1],
                        "columns": [],
                        "is_primary": idx_name == "PRIMARY",
                    }
                idx_map[idx_name]["columns"].append(row[4])
            indexes = list(idx_map.values())

        elif datasource.db_type == "postgresql":
            schema = datasource.schema_name or "public"
            cursor.execute("""
                SELECT i.relname AS index_name,
                       ix.indisunique AS is_unique,
                       ix.indisprimary AS is_primary,
                       array_agg(a.attname ORDER BY x.n) AS columns
                FROM pg_index ix
                JOIN pg_class t ON t.oid = ix.indrelid
                JOIN pg_class i ON i.oid = ix.indexrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                CROSS JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS x(attnum, n)
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = x.attnum
                WHERE n.nspname = %s AND t.relname = %s
                GROUP BY i.relname, ix.indisunique, ix.indisprimary
                ORDER BY i.relname
            """, (schema, table_name))
            for row in cursor.fetchall():
                cols = row[3] if isinstance(row[3], list) else [row[3]] if row[3] else []
                indexes.append({
                    "name": row[0],
                    "unique": bool(row[1]),
                    "is_primary": bool(row[2]),
                    "columns": cols,
                })

        elif datasource.db_type == "sqlserver":
            schema = datasource.schema_name or "dbo"
            cursor.execute("""
                SELECT i.name AS index_name,
                       i.is_unique,
                       i.is_primary_key,
                       c.name AS column_name
                FROM sys.indexes i
                JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
                JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
                JOIN sys.tables t ON i.object_id = t.object_id
                JOIN sys.schemas s ON t.schema_id = s.schema_id
                WHERE s.name = ? AND t.name = ?
                ORDER BY i.name, ic.key_ordinal
            """, (schema, table_name))
            idx_map2: Dict[str, Any] = {}
            for row in cursor.fetchall():
                idx_name = row[0]
                if idx_name not in idx_map2:
                    idx_map2[idx_name] = {
                        "name": idx_name,
                        "unique": bool(row[1]),
                        "is_primary": bool(row[2]),
                        "columns": [],
                    }
                idx_map2[idx_name]["columns"].append(row[3])
            indexes = list(idx_map2.values())

        elif datasource.db_type == "sqlite":
            cursor.execute(f"PRAGMA index_list('{table_name}')")
            for idx_row in cursor.fetchall():
                idx_name = idx_row[1]
                is_unique = bool(idx_row[2])
                cursor2 = conn.cursor()
                cursor2.execute(f"PRAGMA index_info('{idx_name}')")
                idx_cols = [r[2] for r in cursor2.fetchall()]
                indexes.append({
                    "name": idx_name,
                    "unique": is_unique,
                    "is_primary": False,
                    "columns": idx_cols,
                })

        return {"indexes": indexes, "table_name": table_name}
    finally:
        conn.close()
