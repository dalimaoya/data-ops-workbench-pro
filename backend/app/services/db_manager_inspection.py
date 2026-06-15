"""Facade exports for DB manager read-only operations."""

from __future__ import annotations

from app.services.db_manager_ddl_export import export_db_manager_table_ddl
from app.services.db_manager_index_listing import list_db_manager_indexes
from app.services.db_manager_preview import preview_db_manager_table_data
from app.services.db_manager_structure import get_db_manager_table_structure
from app.services.db_manager_table_listing import list_db_manager_tables

__all__ = [
    "export_db_manager_table_ddl",
    "get_db_manager_table_structure",
    "list_db_manager_indexes",
    "list_db_manager_tables",
    "preview_db_manager_table_data",
]
