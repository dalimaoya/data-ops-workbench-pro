"""Index-level DDL actions for the DB manager plugin."""

from __future__ import annotations

from typing import Sequence

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, UserAccount
from app.services.db_manager_core import connect_datasource
from app.services.db_manager_index_sql import build_create_index_sql, build_drop_index_sql
from app.utils.audit import log_operation


def create_index_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    index_name: str,
    columns: Sequence[str],
    unique: bool,
    execute: bool,
) -> dict:
    sql_bundle = build_create_index_sql(
        datasource,
        table_name=table_name,
        index_name=index_name,
        columns=columns,
        unique=unique,
    )
    sql = sql_bundle["sql"]
    col_list = sql_bundle["column_list"]
    result = {"sql": sql, "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"索引 {index_name} 创建成功"
            log_operation(
                db,
                "库表管理",
                "建索引",
                "success",
                target_name=f"{table_name}.{index_name}",
                message=f"在表 {table_name} 创建索引 {index_name} ({col_list})",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
            result["executed"] = False
        finally:
            conn.close()
    return result


def drop_index_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    index_name: str,
    execute: bool,
) -> dict:
    sql = build_drop_index_sql(
        datasource,
        table_name=table_name,
        index_name=index_name,
    )
    result = {"sql": sql, "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"索引 {index_name} 已删除"
            log_operation(
                db,
                "库表管理",
                "删索引",
                "success",
                target_name=f"{table_name}.{index_name}",
                message=f"从表 {table_name} 删除索引 {index_name}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
            result["executed"] = False
        finally:
            conn.close()
    return result
