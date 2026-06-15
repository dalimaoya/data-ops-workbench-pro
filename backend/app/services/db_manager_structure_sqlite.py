"""SQLite table structure inspection for DB manager."""

from __future__ import annotations


def inspect_sqlite_structure(conn, cursor, table_name: str) -> dict:
    columns = []
    primary_keys = []
    indexes = []

    cursor.execute(f"PRAGMA table_info('{table_name}')")
    for row in cursor.fetchall():
        columns.append({
            "name": row[1],
            "type": row[2],
            "is_nullable": not row[3],
            "default_value": row[4],
            "is_primary_key": bool(row[5]),
        })
        if row[5]:
            primary_keys.append(row[1])

    cursor.execute(f"PRAGMA index_list('{table_name}')")
    for idx_row in cursor.fetchall():
        idx_name = idx_row[1]
        is_unique = bool(idx_row[2])
        cursor2 = conn.cursor()
        cursor2.execute(f"PRAGMA index_info('{idx_name}')")
        idx_cols = [r[2] for r in cursor2.fetchall()]
        indexes.append({"name": idx_name, "unique": is_unique, "columns": idx_cols})

    return {
        "table_name": table_name,
        "table_comment": None,
        "columns": columns,
        "primary_keys": primary_keys,
        "indexes": indexes,
    }
