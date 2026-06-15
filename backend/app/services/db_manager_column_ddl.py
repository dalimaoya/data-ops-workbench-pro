"""Column-level DDL actions for the DB manager plugin."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, UserAccount
from app.services.db_manager_column_sql import (
    build_add_column_sql,
    build_drop_column_sql,
    build_modify_column_sqls,
)
from app.services.db_manager_core import connect_datasource
from app.utils.audit import log_operation


def add_column_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    column: object,
    after_column: Optional[str],
    execute: bool,
) -> dict:
    sql_bundle = build_add_column_sql(
        datasource,
        table_name=table_name,
        column=column,
        after_column=after_column,
    )
    sql = sql_bundle["sql"]
    comment_sql = sql_bundle["comment_sql"]
    result = {"sql": sql_bundle["full_sql"], "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            if comment_sql:
                cursor.execute(comment_sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"字段 {column.name} 添加成功"
            log_operation(
                db,
                "库表管理",
                "加字段",
                "success",
                target_name=f"{table_name}.{column.name}",
                message=f"在表 {table_name} 添加字段 {column.name}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            conn.close()
    return result


def drop_column_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    column_name: str,
    execute: bool,
) -> dict:
    sql = build_drop_column_sql(
        datasource,
        table_name=table_name,
        column_name=column_name,
    )
    result = {"sql": sql, "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"字段 {column_name} 已删除"
            log_operation(
                db,
                "库表管理",
                "删字段",
                "success",
                target_name=f"{table_name}.{column_name}",
                message=f"从表 {table_name} 删除字段 {column_name}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            conn.close()
    return result


def modify_column_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    column_name: str,
    new_type: Optional[str],
    new_name: Optional[str],
    new_default: Optional[str],
    new_comment: Optional[str],
    execute: bool,
) -> dict:
    sqls = build_modify_column_sqls(
        datasource,
        table_name=table_name,
        column_name=column_name,
        new_type=new_type,
        new_name=new_name,
        new_default=new_default,
        new_comment=new_comment,
    )

    result = {"sql": "\n".join(sqls) if sqls else "-- No changes specified", "executed": False}
    if execute and sqls:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            for sql in sqls:
                cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"字段 {column_name} 修改成功"
            log_operation(
                db,
                "库表管理",
                "改字段",
                "success",
                target_name=f"{table_name}.{column_name}",
                message=f"修改表 {table_name} 字段 {column_name}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            conn.close()
    return result
