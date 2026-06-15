"""Facade exports for DB manager DDL actions."""

from __future__ import annotations

from app.services.db_manager_column_ddl import (
    add_column_action,
    drop_column_action,
    modify_column_action,
)
from app.services.db_manager_index_ddl import create_index_action, drop_index_action
from app.services.db_manager_table_ddl import (
    create_table_action,
    drop_table_action,
    rename_table_action,
    update_table_comment_action,
)

__all__ = [
    "add_column_action",
    "create_index_action",
    "create_table_action",
    "drop_column_action",
    "drop_index_action",
    "drop_table_action",
    "modify_column_action",
    "rename_table_action",
    "update_table_comment_action",
]
