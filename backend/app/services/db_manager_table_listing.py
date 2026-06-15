"""Table listing operations for the DB manager plugin."""

from __future__ import annotations

from app.models import DatasourceConfig
from app.services.db_manager_core import connect_datasource, get_schema_or_owner


def list_db_manager_tables(
    datasource: DatasourceConfig,
    *,
    keyword: str = "",
) -> dict:
    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        table_rows: list = []

        if datasource.db_type == "mysql":
            cursor.execute(
                "SELECT TABLE_NAME, TABLE_COMMENT, TABLE_ROWS "
                "FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' "
                "ORDER BY TABLE_NAME"
            )
            table_rows = [(r[0], r[1], r[2]) for r in cursor.fetchall()]

        elif datasource.db_type in ("postgresql", "kingbase"):
            schema = get_schema_or_owner(datasource)
            cursor.execute("""
                SELECT c.relname, obj_description(c.oid), c.reltuples::bigint
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s AND c.relkind = 'r'
                ORDER BY c.relname
            """, (schema,))
            table_rows = [(r[0], r[1], r[2] if r[2] and r[2] >= 0 else None) for r in cursor.fetchall()]

        elif datasource.db_type == "sqlserver":
            schema = get_schema_or_owner(datasource)
            cursor.execute("""
                SELECT t.name,
                       CAST(ep.value AS NVARCHAR(MAX)),
                       SUM(p.rows)
                FROM sys.tables t
                LEFT JOIN sys.extended_properties ep
                    ON ep.major_id = t.object_id AND ep.minor_id = 0 AND ep.name = 'MS_Description'
                LEFT JOIN sys.schemas s ON s.schema_id = t.schema_id
                LEFT JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0, 1)
                WHERE s.name = ?
                GROUP BY t.name, ep.value
                ORDER BY t.name
            """, (schema,))
            table_rows = [(r[0], r[1], r[2]) for r in cursor.fetchall()]

        elif datasource.db_type == "oracle":
            owner = get_schema_or_owner(datasource)
            cursor.execute("""
                SELECT tc.table_name, tc.comments, t.num_rows
                FROM all_tab_comments tc
                LEFT JOIN all_tables t ON t.owner = tc.owner AND t.table_name = tc.table_name
                WHERE tc.owner = :1 AND tc.table_type = 'TABLE'
                ORDER BY tc.table_name
            """, (owner,))
            table_rows = [(r[0], r[1], r[2]) for r in cursor.fetchall()]

        elif datasource.db_type == "dm":
            owner = get_schema_or_owner(datasource)
            try:
                cursor.execute("""
                    SELECT tc.TABLE_NAME, tc.COMMENTS, t.NUM_ROWS
                    FROM ALL_TAB_COMMENTS tc
                    LEFT JOIN ALL_TABLES t ON t.OWNER = tc.OWNER AND t.TABLE_NAME = tc.TABLE_NAME
                    WHERE tc.OWNER = ? AND tc.TABLE_TYPE = 'TABLE'
                    ORDER BY tc.TABLE_NAME
                """, (owner,))
                table_rows = [(r[0], r[1], r[2]) for r in cursor.fetchall()]
            except Exception:
                cursor.execute("SELECT TABLE_NAME, COMMENTS FROM ALL_TAB_COMMENTS WHERE OWNER = ? ORDER BY TABLE_NAME", (owner,))
                table_rows = [(r[0], r[1] if len(r) > 1 else None, None) for r in cursor.fetchall()]

        elif datasource.db_type == "sqlite":
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
            table_rows = [(r[0], None, None) for r in cursor.fetchall()]

        kw = keyword.strip().lower()
        all_count = len(table_rows)
        if kw:
            table_rows = [r for r in table_rows if kw in (r[0] or "").lower() or kw in (r[1] or "").lower()]

        return {
            "tables": [
                {
                    "table_name": name,
                    "comment": comment,
                    "row_count_estimate": row_est,
                }
                for name, comment, row_est in table_rows
            ],
            "total_count": all_count,
            "filtered_count": len(table_rows),
        }
    finally:
        conn.close()
