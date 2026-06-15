"""Table-level DDL actions for the DB manager plugin."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, UserAccount
from app.services.db_manager_core import connect_datasource
from app.services.db_manager_table_sql import (
    build_create_table_sql,
    build_drop_table_sql,
    build_rename_table_sql,
    build_update_table_comment_sql,
)
from app.services.db_ops import create_copy_table, qualified_table
from app.services.table_backup import build_backup_table_name
from app.utils.audit import log_operation


def create_table_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    columns: Sequence[object],
    comment: Optional[str],
    execute: bool,
) -> dict:
    sql_bundle = build_create_table_sql(
        datasource,
        table_name=table_name,
        columns=columns,
        comment=comment,
    )
    result = {"sql": sql_bundle["full_sql"], "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql_bundle["sql"])
            for comment_sql in sql_bundle["comment_sqls"]:
                cursor.execute(comment_sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"表 {table_name} 创建成功"
            log_operation(
                db,
                "库表管理",
                "建表",
                "success",
                target_name=table_name,
                message=f"在数据源 {datasource.datasource_name} 创建表 {table_name}",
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


def drop_table_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    backup_first: bool,
) -> dict:
    backup_info = None
    if backup_first:
        backup_conn = None
        try:
            backup_conn = connect_datasource(datasource)
            cursor = backup_conn.cursor()
            backup_name = build_backup_table_name(table_name)
            source_qt = qualified_table(datasource.db_type, table_name, datasource.schema_name)
            create_copy_table(cursor, datasource.db_type, source_qt, backup_name, datasource.schema_name)
            backup_conn.commit()
            backup_info = {"backup_table": backup_name}
        except Exception as exc:
            backup_info = {"backup_error": str(exc)}
        finally:
            if backup_conn:
                backup_conn.close()

    sql = build_drop_table_sql(datasource, table_name)
    conn = connect_datasource(datasource)
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        conn.commit()
        log_operation(
            db,
            "库表管理",
            "删表",
            "success",
            target_name=table_name,
            message=f"删除数据源 {datasource.datasource_name} 的表 {table_name}",
            operator=user.username,
            project_id=datasource.project_id,
        )
        db.commit()
        return {
            "sql": sql,
            "executed": True,
            "message": f"表 {table_name} 已删除",
            "backup": backup_info,
        }
    finally:
        conn.close()


def rename_table_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    old_name: str,
    new_name: str,
    execute: bool,
) -> dict:
    sql = build_rename_table_sql(datasource, old_name=old_name, new_name=new_name)
    result = {"sql": sql, "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = f"表已重命名: {old_name} -> {new_name}"
            log_operation(
                db,
                "库表管理",
                "重命名表",
                "success",
                target_name=f"{old_name} -> {new_name}",
                message=f"在数据源 {datasource.datasource_name} 重命名表 {old_name} 为 {new_name}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            conn.close()
    return result


def update_table_comment_action(
    db: Session,
    datasource: DatasourceConfig,
    user: UserAccount,
    *,
    table_name: str,
    comment: str,
    execute: bool,
) -> dict:
    sql_result = build_update_table_comment_sql(datasource, table_name=table_name, comment=comment)
    if not sql_result["supported"]:
        result = {"sql": sql_result["sql"], "executed": False}
        if sql_result.get("message"):
            result["message"] = sql_result["message"]
        return result

    sql = sql_result["sql"]
    result = {"sql": sql, "executed": False}
    if execute:
        conn = connect_datasource(datasource)
        try:
            cursor = conn.cursor()
            cursor.execute(sql)
            conn.commit()
            result["executed"] = True
            result["message"] = "表注释已更新"
            log_operation(
                db,
                "库表管理",
                "修改表注释",
                "success",
                target_name=table_name,
                message=f"修改表 {table_name} 注释为: {comment[:100]}",
                operator=user.username,
                project_id=datasource.project_id,
            )
            db.commit()
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            conn.close()
    return result
