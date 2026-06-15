"""Table structure inspection dispatch for the DB manager plugin."""

from __future__ import annotations

from app.models import DatasourceConfig
from app.services.db_manager_core import connect_datasource
from app.services.db_manager_structure_mysql import inspect_mysql_structure
from app.services.db_manager_structure_oracle import inspect_oracle_dm_structure
from app.services.db_manager_structure_postgres import (
    inspect_kingbase_structure,
    inspect_postgresql_structure,
)
from app.services.db_manager_structure_sqlite import inspect_sqlite_structure
from app.services.db_manager_structure_sqlserver import inspect_sqlserver_structure


def get_db_manager_table_structure(datasource: DatasourceConfig, table_name: str) -> dict:
    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        if datasource.db_type == "mysql":
            return inspect_mysql_structure(cursor, table_name)
        if datasource.db_type == "postgresql":
            return inspect_postgresql_structure(cursor, datasource, table_name)
        if datasource.db_type == "sqlite":
            return inspect_sqlite_structure(conn, cursor, table_name)
        if datasource.db_type in ("oracle", "dm"):
            return inspect_oracle_dm_structure(cursor, datasource, table_name)
        if datasource.db_type == "kingbase":
            return inspect_kingbase_structure(cursor, datasource, table_name)
        if datasource.db_type == "sqlserver":
            return inspect_sqlserver_structure(cursor, datasource, table_name)
        return {
            "table_name": table_name,
            "table_comment": None,
            "columns": [],
            "primary_keys": [],
            "indexes": [],
        }
    finally:
        conn.close()
