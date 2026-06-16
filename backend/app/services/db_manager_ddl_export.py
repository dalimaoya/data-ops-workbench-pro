"""DDL export operations for the DB manager plugin."""

from __future__ import annotations

from app.models import DatasourceConfig
from app.services.db_manager_core import DBManagerError, connect_datasource, get_schema_or_owner
from app.i18n import t


def export_db_manager_table_ddl(
    datasource: DatasourceConfig,
    *,
    table_name: str,
    include_indexes: bool,
) -> dict:
    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        ddl = ""

        if datasource.db_type == "mysql":
            cursor.execute(f"SHOW CREATE TABLE `{table_name}`")
            row = cursor.fetchone()
            ddl = row[1] + ";" if row and len(row) > 1 else ""

        elif datasource.db_type in ("postgresql", "kingbase"):
            schema = get_schema_or_owner(datasource)
            cursor.execute("""
                SELECT c.column_name, c.data_type, c.is_nullable, c.column_default,
                       c.character_maximum_length, c.numeric_precision, c.numeric_scale
                FROM information_schema.columns c
                WHERE c.table_schema = %s AND c.table_name = %s
                ORDER BY c.ordinal_position
            """, (schema, table_name))
            cols = cursor.fetchall()
            if not cols:
                raise DBManagerError(t("db_manager.table_not_found_or_no_columns"), status_code=404)
            col_lines = []
            for c in cols:
                col_name, dtype, nullable, default, char_len, num_prec, num_scale = c
                type_str = dtype.upper()
                if char_len:
                    type_str = f"{type_str}({char_len})"
                elif num_prec and dtype not in ("integer", "bigint", "smallint"):
                    type_str = f"{type_str}({num_prec},{num_scale or 0})"
                parts = [f'  "{col_name}" {type_str}']
                if nullable == "NO":
                    parts.append("NOT NULL")
                if default is not None:
                    parts.append(f"DEFAULT {default}")
                col_lines.append(" ".join(parts))
            cursor.execute("""
                SELECT kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                WHERE tc.table_schema = %s AND tc.table_name = %s AND tc.constraint_type = 'PRIMARY KEY'
                ORDER BY kcu.ordinal_position
            """, (schema, table_name))
            pk_cols = [r[0] for r in cursor.fetchall()]
            if pk_cols:
                pk_str = ", ".join(f'"{c}"' for c in pk_cols)
                col_lines.append(f"  PRIMARY KEY ({pk_str})")
            ddl = f'CREATE TABLE "{table_name}" (\n' + ",\n".join(col_lines) + "\n);"
            if include_indexes:
                cursor.execute("""
                    SELECT indexdef FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s
                      AND indexname NOT IN (
                          SELECT constraint_name FROM information_schema.table_constraints
                          WHERE table_schema = %s AND table_name = %s AND constraint_type = 'PRIMARY KEY'
                      )
                """, (schema, table_name, schema, table_name))
                for r in cursor.fetchall():
                    ddl += f"\n{r[0]};"

        elif datasource.db_type == "sqlite":
            cursor.execute(f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{table_name}'")
            row = cursor.fetchone()
            ddl = row[0] + ";" if row and row[0] else ""
            if include_indexes:
                cursor.execute(f"SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='{table_name}' AND sql IS NOT NULL")
                for r in cursor.fetchall():
                    ddl += f"\n{r[0]};"

        elif datasource.db_type == "sqlserver":
            schema = get_schema_or_owner(datasource)
            cursor.execute("""
                SELECT c.COLUMN_NAME, c.DATA_TYPE, c.IS_NULLABLE, c.COLUMN_DEFAULT,
                       c.CHARACTER_MAXIMUM_LENGTH, c.NUMERIC_PRECISION, c.NUMERIC_SCALE
                FROM INFORMATION_SCHEMA.COLUMNS c
                WHERE c.TABLE_SCHEMA = ? AND c.TABLE_NAME = ?
                ORDER BY c.ORDINAL_POSITION
            """, (schema, table_name))
            cols = cursor.fetchall()
            col_lines = []
            for c in cols:
                col_name, dtype, nullable, default, char_len, num_prec, num_scale = c
                type_str = dtype.upper()
                if char_len and char_len > 0:
                    type_str = f"{type_str}({char_len})" if char_len != -1 else f"{type_str}(MAX)"
                elif num_prec and dtype.lower() not in ("int", "bigint", "smallint", "tinyint"):
                    type_str = f"{type_str}({num_prec},{num_scale or 0})"
                parts = [f"  [{col_name}] {type_str}"]
                if nullable == "NO":
                    parts.append("NOT NULL")
                if default is not None:
                    parts.append(f"DEFAULT {default}")
                col_lines.append(" ".join(parts))
            ddl = f"CREATE TABLE [{table_name}] (\n" + ",\n".join(col_lines) + "\n);"

        elif datasource.db_type in ("oracle", "dm"):
            owner = get_schema_or_owner(datasource)
            owner_param, table_param = (":1", ":2") if datasource.db_type == "oracle" else ("?", "?")
            cursor.execute(f"""
                SELECT column_name, data_type, nullable, data_default, data_length, data_precision, data_scale
                FROM all_tab_columns
                WHERE owner = {owner_param} AND table_name = {table_param}
                ORDER BY column_id
            """, (owner, table_name.upper()))
            cols = cursor.fetchall()
            col_lines = []
            for c in cols:
                col_name, dtype, nullable, default, data_len, prec, scale = c
                type_str = dtype
                if dtype in ("VARCHAR2", "CHAR", "NVARCHAR2"):
                    type_str = f"{dtype}({data_len})"
                elif dtype == "NUMBER" and prec:
                    type_str = f"NUMBER({prec},{scale or 0})"
                parts = [f'  "{col_name}" {type_str}']
                if nullable == "N":
                    parts.append("NOT NULL")
                if default:
                    parts.append(f"DEFAULT {str(default).strip()}")
                col_lines.append(" ".join(parts))
            ddl = f'CREATE TABLE "{table_name}" (\n' + ",\n".join(col_lines) + "\n);"

        return {"ddl": ddl, "table_name": table_name}
    except DBManagerError:
        raise
    except Exception as exc:
        raise DBManagerError(t("db_manager.export_ddl_failed", err=str(exc)), status_code=500)
    finally:
        conn.close()
