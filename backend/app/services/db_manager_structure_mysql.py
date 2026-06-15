"""MySQL table structure inspection for DB manager."""

from __future__ import annotations

from typing import Any, Dict


def inspect_mysql_structure(cursor, table_name: str) -> dict:
    columns = []
    primary_keys = []
    indexes = []

    cursor.execute(f"DESCRIBE `{table_name}`")
    for row in cursor.fetchall():
        columns.append({
            "name": row[0],
            "type": row[1],
            "is_nullable": row[2] == "YES",
            "default_value": row[4] if len(row) > 4 else None,
            "is_primary_key": row[3] == "PRI" if len(row) > 3 else False,
            "extra": row[5] if len(row) > 5 else None,
        })
        if len(row) > 3 and row[3] == "PRI":
            primary_keys.append(row[0])

    cursor.execute(f"SHOW INDEX FROM `{table_name}`")
    idx_map: Dict[str, Any] = {}
    for irow in cursor.fetchall():
        idx_name = irow[2]
        if idx_name not in idx_map:
            idx_map[idx_name] = {
                "name": idx_name,
                "unique": not irow[1],
                "columns": [],
            }
        idx_map[idx_name]["columns"].append(irow[4])
    indexes = list(idx_map.values())

    cursor.execute(
        f"SELECT TABLE_COMMENT FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{table_name}'"
    )
    comment_row = cursor.fetchone()
    table_comment = comment_row[0] if comment_row else None

    return {
        "table_name": table_name,
        "table_comment": table_comment,
        "columns": columns,
        "primary_keys": primary_keys,
        "indexes": indexes,
    }
