"""Shared read/query service for managed table browsing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, TableConfig
from app.services.data_filter import build_table_filter_clause
from app.services.db_ops import exec_sql, placeholder, qualified_table, quote_col
from app.utils.remote_db import _connect, ssh_config_from_ds


class DataReadError(RuntimeError):
    pass


class DataReadInputError(ValueError):
    pass


@dataclass
class BrowseTableResult:
    columns: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    allow_insert_rows: int = 0
    allow_delete_rows: int = 0

    def to_response(self) -> dict:
        return {
            "columns": self.columns,
            "rows": self.rows,
            "total": self.total,
            "page": self.page,
            "page_size": self.page_size,
            "allow_insert_rows": self.allow_insert_rows,
            "allow_delete_rows": self.allow_delete_rows,
        }


@dataclass
class ExportInfoResult:
    table_config_id: int
    table_alias: Optional[str]
    table_name: str
    config_version: int
    field_count: int
    estimated_rows: int

    def to_response(self) -> dict:
        return {
            "table_config_id": self.table_config_id,
            "table_alias": self.table_alias,
            "table_name": self.table_name,
            "config_version": self.config_version,
            "field_count": self.field_count,
            "estimated_rows": self.estimated_rows,
        }


def get_max_primary_key(
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
) -> Optional[int]:
    pk_fields = [field.strip() for field in table_config.primary_key_fields.split(",") if field.strip()]
    if len(pk_fields) != 1:
        return None
    pk_field = pk_fields[0]
    pk_config = next((field for field in fields if field.field_name == pk_field), None)
    if not pk_config or not _is_integer_type(pk_config.db_data_type):
        return None

    conn = None
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        exec_sql(cur, datasource.db_type, f"SELECT MAX({quote_col(datasource.db_type, pk_field)}) FROM {table_qt}", [])
        row = cur.fetchone()
        max_value = row[0] if row and row[0] is not None else 0
        return int(max_value)
    except Exception:
        return None
    finally:
        if conn:
            conn.close()


def browse_managed_table(
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    structured_filters: Optional[str],
    page: int,
    page_size: int,
    user_role: str,
) -> BrowseTableResult:
    display_fields = [field for field in fields if field.is_displayed]
    can_write = 1 if user_role in ("superadmin", "admin", "operator") else 0
    if not display_fields:
        return BrowseTableResult(
            page=page,
            page_size=page_size,
            allow_insert_rows=table_config.allow_insert_rows if can_write else 0,
            allow_delete_rows=table_config.allow_delete_rows if can_write else 0,
        )

    conn = None
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        filters = build_table_filter_clause(
            datasource.db_type,
            display_fields,
            keyword=keyword,
            field_filters=field_filters,
            structured_filters=structured_filters,
        )

        exec_sql(cur, datasource.db_type, f"SELECT COUNT(*) FROM {table_qt}{filters.where_sql}", filters.params)
        total = int(cur.fetchone()[0] or 0)

        col_names = [field.field_name for field in display_fields]
        cols_sql = ", ".join(quote_col(datasource.db_type, col) for col in col_names)
        offset = (page - 1) * page_size
        data_sql, data_params = _build_page_query(
            datasource.db_type,
            table_config,
            table_qt,
            cols_sql,
            filters.where_sql,
            filters.params,
            page_size,
            offset,
        )
        exec_sql(cur, datasource.db_type, data_sql, data_params)
        rows = _rows_to_dicts(cur.fetchall(), col_names)

        return BrowseTableResult(
            columns=_build_column_meta(table_config, display_fields, user_role),
            rows=rows,
            total=total,
            page=page,
            page_size=page_size,
            allow_insert_rows=table_config.allow_insert_rows if can_write else 0,
            allow_delete_rows=table_config.allow_delete_rows if can_write else 0,
        )
    except ValueError as exc:
        raise DataReadInputError(str(exc)) from exc
    except Exception as exc:
        raise DataReadError(t("data_maintenance.query_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def get_export_info(
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
) -> ExportInfoResult:
    export_fields = [field for field in fields if field.include_in_export]
    estimated_rows = -1
    conn = None
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        exec_sql(cur, datasource.db_type, f"SELECT COUNT(*) FROM {table_qt}", [])
        estimated_rows = int(cur.fetchone()[0] or 0)
    except Exception:
        estimated_rows = -1
    finally:
        if conn:
            conn.close()

    return ExportInfoResult(
        table_config_id=table_config.id,
        table_alias=table_config.table_alias,
        table_name=table_config.table_name,
        config_version=table_config.config_version,
        field_count=len(export_fields),
        estimated_rows=estimated_rows,
    )


def query_table_rows(
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    keyword: Optional[str],
    field_filters: Optional[str],
    structured_filters: Optional[str] = None,
) -> list:
    conn = None
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        filters = build_table_filter_clause(
            datasource.db_type,
            fields,
            keyword=keyword,
            field_filters=field_filters,
            structured_filters=structured_filters,
        )
        col_names = [field.field_name for field in fields]
        cols_sql = ", ".join(quote_col(datasource.db_type, col) for col in col_names)
        exec_sql(cur, datasource.db_type, f"SELECT {cols_sql} FROM {table_qt}{filters.where_sql}", filters.params)
        return cur.fetchall()
    except ValueError as exc:
        raise DataReadInputError(str(exc)) from exc
    except Exception as exc:
        raise DataReadError(t("data_maintenance.query_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def _open_connection(datasource: DatasourceConfig, table_config: TableConfig, password: str):
    return _connect(
        datasource.db_type,
        datasource.host,
        datasource.port,
        datasource.username,
        password,
        table_config.db_name,
        table_config.schema_name,
        datasource.charset,
        datasource.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(datasource),
    )


def _build_page_query(
    db_type: str,
    table_config: TableConfig,
    table_qt: str,
    cols_sql: str,
    where_sql: str,
    params: list,
    page_size: int,
    offset: int,
) -> tuple[str, list]:
    order_col = quote_col(db_type, _first_order_field(table_config))
    ph = placeholder(db_type)
    if db_type == "sqlserver":
        return (
            f"SELECT {cols_sql} FROM {table_qt}{where_sql} ORDER BY {order_col} OFFSET {ph} ROWS FETCH NEXT {ph} ROWS ONLY",
            params + [offset, page_size],
        )
    if db_type in ("oracle", "dm"):
        return (
            "SELECT * FROM (SELECT a.*, ROWNUM rn FROM "
            f"(SELECT {cols_sql} FROM {table_qt}{where_sql} ORDER BY {order_col}) a "
            f"WHERE ROWNUM <= {offset + page_size}) WHERE rn > {offset}",
            params,
        )
    return (
        f"SELECT {cols_sql} FROM {table_qt}{where_sql} LIMIT {ph} OFFSET {ph}",
        params + [page_size, offset],
    )


def _first_order_field(table_config: TableConfig) -> str:
    pk_fields = [field.strip() for field in table_config.primary_key_fields.split(",") if field.strip()]
    return pk_fields[0] if pk_fields else "id"


def _rows_to_dicts(raw_rows: list, col_names: list[str]) -> list[dict]:
    rows = []
    for raw in raw_rows:
        row_dict = {}
        for idx, col_name in enumerate(col_names):
            row_dict[col_name] = str(raw[idx]) if raw[idx] is not None else None
        rows.append(row_dict)
    return rows


def _build_column_meta(table_config: TableConfig, display_fields: list[FieldConfig], user_role: str) -> list[dict]:
    columns = []
    for field in display_fields:
        effective_editable = field.is_editable
        if effective_editable and field.editable_roles:
            allowed_roles = [role.strip() for role in field.editable_roles.split(",") if role.strip()]
            if allowed_roles and user_role not in allowed_roles:
                effective_editable = 0
        columns.append({
            "field_name": field.field_name,
            "field_alias": field.field_alias or field.field_name,
            "db_data_type": field.db_data_type,
            "is_primary_key": field.is_primary_key,
            "is_editable": effective_editable,
            "is_system_field": field.is_system_field,
            "editable_roles": field.editable_roles,
        })
    return columns


def _is_integer_type(db_data_type: Optional[str]) -> bool:
    dtype = (db_data_type or "").lower()
    return any(marker in dtype for marker in ("int", "bigint", "smallint", "serial"))
