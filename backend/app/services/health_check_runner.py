"""Execution service for datasource health checks."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import (
    DatasourceConfig,
    HealthCheckConfig,
    HealthCheckResult,
    Notification,
    TableConfig,
    UserAccount,
)
from app.services.db_ops import qualified_table
from app.services.project_context import infer_project_id_from_datasource, infer_project_id_from_table
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, compute_structure_hash, list_columns, ssh_config_from_ds

_BJT = timezone(timedelta(hours=8))


def run_single_table_structure_check(
    db: Session,
    user: UserAccount,
    table_config_id: int,
    *,
    rebaseline: bool = False,
) -> dict:
    """单表结构检测(融入库表管理):对比远端列结构哈希与基线,写回 console 口径的
    structure_check_status(normal / changed / error)。rebaseline=True 时把当前结构设为新基线
    并标记 normal(用于确认/接受一次变更)。返回检测结论。"""
    from app.services.maintenance_lookup import get_table_config  # 项目级权限 + 查表
    from app.utils.audit import log_operation

    tc = get_table_config(db, table_config_id, user, action="view")
    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == tc.datasource_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        tc.structure_check_status = "error"
        db.commit()
        return {"status": "error", "message": "数据源不存在", "field_count": 0}

    pwd = decrypt_password(ds.password_encrypted)
    try:
        columns = list_columns(
            ds.db_type, ds.host, ds.port, ds.username, pwd, tc.table_name,
            database=tc.db_name or ds.database_name,
            schema=tc.schema_name or ds.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception:
        columns = []

    if not columns:
        tc.structure_check_status = "error"
        db.commit()
        log_operation(db, "健康巡检", "单表结构检测", "failed",
                      target_id=tc.id, target_name=tc.table_name,
                      message=f"{tc.table_name}:源表不存在或无法连接",
                      operator=user.username, project_id=tc.project_id)
        db.commit()
        return {"status": "error", "message": "源表不存在或无法连接", "field_count": 0}

    new_hash = compute_structure_hash(columns)
    old_hash = tc.structure_version_hash
    if rebaseline:
        tc.structure_version_hash = new_hash
        tc.structure_check_status = "normal"
        status, msg = "normal", "已将当前结构设为基线"
    elif old_hash and new_hash != old_hash:
        tc.structure_check_status = "changed"
        status, msg = "changed", "表结构已变更(与基线不一致,可能影响回写/填报映射)"
    else:
        if not old_hash:
            tc.structure_version_hash = new_hash  # 首次建立基线
        tc.structure_check_status = "normal"
        status, msg = "normal", "表结构无变化"

    log_operation(db, "健康巡检", "单表结构检测", "success",
                  target_id=tc.id, target_name=tc.table_name,
                  message=f"{tc.table_name}:{msg}",
                  operator=user.username, project_id=tc.project_id)
    db.commit()
    return {"status": status, "message": msg, "field_count": len(columns)}


def _gen_batch_no() -> str:
    return f"HC_{datetime.now(_BJT).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:4].upper()}"


def run_datasource_health_check(db: Session, user: UserAccount) -> dict:
    """Execute health check on all enabled data sources."""
    batch_no = _gen_batch_no()
    results_out = []
    datasources = db.query(DatasourceConfig).filter(
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status != "disabled",
    ).all()

    cfg = db.query(HealthCheckConfig).first()
    slow_threshold = cfg.slow_threshold_ms if cfg else 5000

    for datasource in datasources:
        _check_datasource(
            db,
            user=user,
            datasource=datasource,
            batch_no=batch_no,
            slow_threshold=slow_threshold,
            results_out=results_out,
        )

    db.commit()

    total = len(results_out)
    errors = sum(1 for result in results_out if result["status"] == "error")
    warnings = sum(1 for result in results_out if result["status"] == "warning")

    return {
        "batch_no": batch_no,
        "total_checks": total,
        "errors": errors,
        "warnings": warnings,
        "datasource_count": len(datasources),
        "results": results_out,
    }


def _check_datasource(
    db: Session,
    *,
    user: UserAccount,
    datasource: DatasourceConfig,
    batch_no: str,
    slow_threshold: int,
    results_out: list[dict],
) -> None:
    password = decrypt_password(datasource.password_encrypted)
    conn = None
    t0 = time.time()
    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            password,
            database=datasource.database_name,
            schema=datasource.schema_name,
            charset=datasource.charset,
            timeout=datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
        elapsed_ms = int((time.time() - t0) * 1000)
        conn_status = "ok"
        conn_msg = f"连接成功 ({elapsed_ms}ms)"
    except Exception as exc:
        elapsed_ms = int((time.time() - t0) * 1000)
        conn_status = "error"
        conn_msg = f"连接失败: {str(exc)[:200]}"

    _record_result(
        db,
        batch_no=batch_no,
        datasource_id=datasource.id,
        project_id=datasource.project_id,
        check_item="connection",
        check_status=conn_status,
        check_message=conn_msg,
        response_time_ms=elapsed_ms,
        operator_user=user.username,
    )
    results_out.append({
        "datasource_id": datasource.id,
        "datasource_name": datasource.datasource_name,
        "check_item": "connection",
        "status": conn_status,
        "message": conn_msg,
        "response_time_ms": elapsed_ms,
    })

    _record_response_time_check(
        db,
        user=user,
        datasource=datasource,
        batch_no=batch_no,
        elapsed_ms=elapsed_ms,
        slow_threshold=slow_threshold,
        results_out=results_out,
    )

    if conn_status == "error":
        _create_notification(db, user.id, f"数据源「{datasource.datasource_name}」不可达", conn_msg, "error")
        _close_connection(conn)
        return

    tables = db.query(TableConfig).filter(
        TableConfig.datasource_id == datasource.id,
        TableConfig.is_deleted == 0,
        TableConfig.status != "disabled",
    ).all()

    for table_config in tables:
        _check_table(
            db,
            user=user,
            datasource=datasource,
            password=password,
            conn=conn,
            table_config=table_config,
            batch_no=batch_no,
            results_out=results_out,
        )

    _close_connection(conn)


def _record_response_time_check(
    db: Session,
    *,
    user: UserAccount,
    datasource: DatasourceConfig,
    batch_no: str,
    elapsed_ms: int,
    slow_threshold: int,
    results_out: list[dict],
) -> None:
    resp_status = "ok" if elapsed_ms <= slow_threshold else "warning"
    resp_msg = f"响应时间 {elapsed_ms}ms" + (f" (超过阈值 {slow_threshold}ms)" if resp_status == "warning" else "")
    _record_result(
        db,
        batch_no=batch_no,
        datasource_id=datasource.id,
        project_id=datasource.project_id,
        check_item="response_time",
        check_status=resp_status,
        check_message=resp_msg,
        response_time_ms=elapsed_ms,
        operator_user=user.username,
    )
    results_out.append({
        "datasource_id": datasource.id,
        "datasource_name": datasource.datasource_name,
        "check_item": "response_time",
        "status": resp_status,
        "message": resp_msg,
        "response_time_ms": elapsed_ms,
    })


def _check_table(
    db: Session,
    *,
    user: UserAccount,
    datasource: DatasourceConfig,
    password: str,
    conn,
    table_config: TableConfig,
    batch_no: str,
    results_out: list[dict],
) -> None:
    try:
        columns = list_columns(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            password,
            table_config.table_name,
            database=table_config.db_name or datasource.database_name,
            schema=table_config.schema_name or datasource.schema_name,
            charset=datasource.charset,
            timeout=datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
        table_exists = len(columns) > 0
    except Exception:
        table_exists = False
        columns = []

    table_label = table_config.table_alias or table_config.table_name
    te_status = "ok" if table_exists else "error"
    te_msg = "源表存在" if table_exists else "源表不存在"
    _record_result(
        db,
        batch_no=batch_no,
        datasource_id=datasource.id,
        table_config_id=table_config.id,
        project_id=table_config.project_id or datasource.project_id,
        check_item="table_exists",
        check_status=te_status,
        check_message=te_msg,
        operator_user=user.username,
    )
    results_out.append({
        "datasource_id": datasource.id,
        "datasource_name": datasource.datasource_name,
        "table_config_id": table_config.id,
        "table_name": table_label,
        "check_item": "table_exists",
        "status": te_status,
        "message": te_msg,
    })

    if not table_exists:
        table_config.structure_check_status = "source_not_found"
        _create_notification(
            db,
            user.id,
            f"源表不存在：{table_config.table_name}",
            f"数据源「{datasource.datasource_name}」中的表「{table_config.table_name}」不存在",
            "error",
        )
        return

    _record_structure_check(
        db,
        user=user,
        datasource=datasource,
        table_config=table_config,
        columns=columns,
        batch_no=batch_no,
        results_out=results_out,
    )
    _record_row_count_check(
        db,
        user=user,
        datasource=datasource,
        conn=conn,
        table_config=table_config,
        batch_no=batch_no,
        results_out=results_out,
    )


def _record_structure_check(
    db: Session,
    *,
    user: UserAccount,
    datasource: DatasourceConfig,
    table_config: TableConfig,
    columns: list[dict],
    batch_no: str,
    results_out: list[dict],
) -> None:
    new_hash = compute_structure_hash(columns)
    old_hash = table_config.structure_version_hash
    if old_hash and new_hash != old_hash:
        struct_status = "warning"
        struct_msg = "表结构发生变化"
        detail = json.dumps({"old_hash": old_hash, "new_hash": new_hash})
    else:
        struct_status = "ok"
        struct_msg = "表结构无变化"
        detail = None

    _record_result(
        db,
        batch_no=batch_no,
        datasource_id=datasource.id,
        table_config_id=table_config.id,
        project_id=table_config.project_id or datasource.project_id,
        check_item="structure",
        check_status=struct_status,
        check_message=struct_msg,
        detail_json=detail,
        operator_user=user.username,
    )
    results_out.append({
        "datasource_id": datasource.id,
        "datasource_name": datasource.datasource_name,
        "table_config_id": table_config.id,
        "table_name": table_config.table_alias or table_config.table_name,
        "check_item": "structure",
        "status": struct_status,
        "message": struct_msg,
    })

    if struct_status == "warning":
        _create_notification(db, user.id, f"表结构变化：{table_config.table_name}", struct_msg, "warning")


def _record_row_count_check(
    db: Session,
    *,
    user: UserAccount,
    datasource: DatasourceConfig,
    conn,
    table_config: TableConfig,
    batch_no: str,
    results_out: list[dict],
) -> None:
    try:
        row_count = _count_rows(conn, datasource.db_type, table_config.table_name, table_config.schema_name or datasource.schema_name)
    except Exception:
        return

    _record_result(
        db,
        batch_no=batch_no,
        datasource_id=datasource.id,
        table_config_id=table_config.id,
        project_id=table_config.project_id or datasource.project_id,
        check_item="row_count",
        check_status="info",
        check_message=f"当前行数: {row_count}",
        detail_json=json.dumps({"row_count": row_count}),
        operator_user=user.username,
    )
    results_out.append({
        "datasource_id": datasource.id,
        "datasource_name": datasource.datasource_name,
        "table_config_id": table_config.id,
        "table_name": table_config.table_alias or table_config.table_name,
        "check_item": "row_count",
        "status": "info",
        "message": f"当前行数: {row_count}",
        "row_count": row_count,
    })


def _record_result(
    db: Session,
    *,
    batch_no: str,
    datasource_id: int,
    check_item: str,
    check_status: str,
    check_message: str,
    operator_user: str,
    table_config_id: int | None = None,
    project_id: int | None = None,
    detail_json: str | None = None,
    response_time_ms: int | None = None,
) -> None:
    resolved_project_id = (
        project_id
        or infer_project_id_from_table(db, table_config_id)
        or infer_project_id_from_datasource(db, datasource_id)
    )
    db.add(HealthCheckResult(
        project_id=resolved_project_id,
        check_batch_no=batch_no,
        datasource_id=datasource_id,
        table_config_id=table_config_id,
        check_item=check_item,
        check_status=check_status,
        check_message=check_message,
        detail_json=detail_json,
        response_time_ms=response_time_ms,
        operator_user=operator_user,
    ))


def _count_rows(conn, db_type: str, table_name: str, schema_name: str | None = None) -> int:
    cursor = conn.cursor()
    try:
        cursor.execute(f"SELECT COUNT(*) FROM {qualified_table(db_type, table_name, schema_name)}")
        row = cursor.fetchone()
        return row[0] if row else 0
    finally:
        cursor.close()


def _create_notification(db: Session, user_id: int, title: str, message: str, level: str) -> None:
    db.add(Notification(
        user_id=user_id,
        title=title,
        message=message,
        type=level,
    ))


def _close_connection(conn) -> None:
    if not conn:
        return
    try:
        conn.close()
    except Exception:
        pass
