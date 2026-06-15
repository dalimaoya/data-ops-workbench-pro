"""Dashboard endpoints: stats, recent operations, alerts, trends, health, top tables.

All endpoints are scoped to the selected project (and optional folder) via the
global project context query params, layered on top of resource permission
filtering. For admins the permission filter is a no-op, so the explicit project
scope is what prevents the dashboard from leaking other projects' data.
"""

import re
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, exists

from app.database import get_db
from app.models import (
    DatasourceConfig, TableConfig, TemplateExportLog,
    ImportTaskLog, WritebackLog, SystemOperationLog, UserAccount,
    ProjectResourceBinding,
    _now_bjt, _BJT,
)
from app.utils.auth import get_current_user
from app.utils.permissions import get_permitted_datasource_ids
from app.i18n import t
from app.services.project_context import resolve_project_id
from app.services.project_permissions import (
    apply_table_config_resource_permission_filter,
    is_admin_scope,
)

router = APIRouter(prefix="/api/dashboard", tags=["总览"])


TABLE_SCOPED_OPERATION_MODULES = (
    "数据维护",
    "纳管表配置",
    "数据脱敏",
    "AI预填",
)


def _visible_table_query(db: Session, user: UserAccount):
    query = db.query(TableConfig).filter(TableConfig.is_deleted == 0)
    return apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=None,
        action="view",
    )


def _scoped_table_ids(
    db: Session, user: UserAccount, project_id: Optional[int], folder_id: Optional[int]
) -> tuple[int, list[int]]:
    """Resolve the selected project and the visible table ids scoped to it.

    Permission filtering (admin = all) is applied first, then the selected
    project (and optional folder) narrows it. Returns (resolved_project_id,
    [table_id]). An empty id list means "nothing visible in this scope".
    """
    pid = resolve_project_id(db, project_id)
    query = _visible_table_query(db, user).filter(TableConfig.project_id == pid)
    if folder_id:
        query = query.filter(exists().where(and_(
            ProjectResourceBinding.resource_type == "table_config",
            ProjectResourceBinding.resource_id == TableConfig.id,
            ProjectResourceBinding.project_id == TableConfig.project_id,
            ProjectResourceBinding.is_deleted == 0,
            ProjectResourceBinding.folder_id == folder_id,
        )))
    table_ids = [row[0] for row in query.with_entities(TableConfig.id).all()]
    return pid, table_ids


def _table_scoped_system_log_query(db: Session, user: UserAccount, pid: int):
    query = (
        db.query(SystemOperationLog)
        .join(TableConfig, TableConfig.id == SystemOperationLog.target_id)
        .filter(
            TableConfig.is_deleted == 0,
            SystemOperationLog.project_id == pid,
            SystemOperationLog.operation_module.in_(TABLE_SCOPED_OPERATION_MODULES),
        )
    )
    return apply_table_config_resource_permission_filter(
        db,
        query,
        user=user,
        project_id=pid,
        action="view",
    )


def _apply_datasource_scope(query, db: Session, user: UserAccount, pid: int):
    query = query.filter(DatasourceConfig.project_id == pid)
    permitted_ids = get_permitted_datasource_ids(db, user)
    if permitted_ids is None:
        return query
    if not permitted_ids:
        return query.filter(False)
    return query.filter(DatasourceConfig.id.in_(permitted_ids))


@router.get("/stats")
def dashboard_stats(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """基础统计：数据源数量、已纳管表数量、今日导出/导入/回写次数（按所选项目/目录过滤）。"""
    pid, table_ids = _scoped_table_ids(db, user, project_id, folder_id)

    ds_query = db.query(DatasourceConfig.id).filter(DatasourceConfig.is_deleted == 0)
    ds_count = _apply_datasource_scope(ds_query, db, user, pid).count()

    tc_count = len(table_ids)

    today_start = _now_bjt().replace(hour=0, minute=0, second=0, microsecond=0)

    def _today_count(model) -> int:
        if not table_ids:
            return 0
        return db.query(model).filter(
            model.created_at >= today_start,
            model.table_config_id.in_(table_ids),
        ).count()

    export_today = _today_count(TemplateExportLog)
    import_today = _today_count(ImportTaskLog)
    writeback_today = _today_count(WritebackLog)

    structure_abnormal = 0
    if table_ids:
        structure_abnormal = db.query(TableConfig.id).filter(
            TableConfig.id.in_(table_ids),
            TableConfig.structure_check_status == "changed",
        ).count()

    return {
        "datasource_count": ds_count,
        "table_count": tc_count,
        "today_export": export_today,
        "today_import": import_today,
        "today_writeback": writeback_today,
        "structure_abnormal": structure_abnormal,
    }


@router.get("/recent-operations")
def recent_operations(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """最近 20 条操作记录，包含表别名和详细描述（限所选项目）。"""
    pid = resolve_project_id(db, project_id)
    if is_admin_scope(user):
        query = db.query(SystemOperationLog).filter(SystemOperationLog.project_id == pid)
    else:
        query = _table_scoped_system_log_query(db, user, pid)
    logs = query.order_by(SystemOperationLog.id.desc()).limit(20).all()
    result = []
    for log in logs:
        # 尝试获取表别名
        table_alias = None
        if log.target_id:
            tc = db.query(TableConfig).filter(TableConfig.id == log.target_id).first()
            if tc:
                table_alias = tc.table_alias or tc.table_name

        # 构建可读描述
        readable_desc = _build_readable_desc(log, table_alias)

        result.append({
            "id": log.id,
            "operation_type": log.operation_type,
            "operation_module": log.operation_module,
            "target_name": log.target_name,
            "table_alias": table_alias,
            "operation_status": log.operation_status,
            "operation_message": log.operation_message,
            "readable_desc": readable_desc,
            "operator_user": log.operator_user,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        })
    return result


def _build_readable_desc(log: SystemOperationLog, table_alias: str = None) -> str:
    """根据操作类型构建可读描述。"""
    alias = table_alias or log.target_name or "未知表"
    msg = log.operation_message or ""
    op = log.operation_type or ""

    if "回写" in op or "执行回写" in op:
        # 从 message 中提取更新/新增数
        m = re.search(r"更新\s*(\d+).*新增\s*(\d+)", msg)
        if m:
            return "回写【{}】表，更新 {} 行，新增 {} 行".format(alias, m.group(1), m.group(2))
        return "回写【{}】表".format(alias)

    if "导出" in op:
        m = re.search(r"(\d+)\s*行", msg)
        if m:
            return "导出【{}】模板，共 {} 行".format(alias, m.group(1))
        return "导出【{}】模板".format(alias)

    if "导入" in op:
        m = re.search(r"通过\s*(\d+).*失败\s*(\d+)", msg)
        if m:
            return "导入【{}】模板，校验通过 {} 行，失败 {} 行".format(alias, m.group(1), m.group(2))
        return "导入【{}】模板".format(alias)

    if "删除" in op:
        m = re.search(r"删除\s*(\d+)\s*行", msg)
        if m:
            return "删除【{}】{} 行数据".format(alias, m.group(1))
        return "删除【{}】数据".format(alias)

    if "在线编辑" in op:
        m = re.search(r"更新\s*(\d+)", msg)
        if m:
            return "在线编辑【{}】表，更新 {} 行".format(alias, m.group(1))
        return "在线编辑【{}】表".format(alias)

    if "在线新增" in op:
        return "在线新增【{}】1 行数据".format(alias)

    # 其他操作保持原始 message
    if msg:
        return msg
    return "{} - {}".format(op, alias)


@router.get("/alerts")
def dashboard_alerts(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """待处理提醒：表结构变化提醒、导入失败提醒（限所选项目/目录）。"""
    pid, table_ids = _scoped_table_ids(db, user, project_id, folder_id)
    alerts = []

    # 表结构变化
    changed_tables = []
    if table_ids:
        changed_tables = (
            db.query(TableConfig)
            .filter(
                TableConfig.id.in_(table_ids),
                TableConfig.structure_check_status == "changed",
            )
            .all()
        )
    for tc in changed_tables:
        alerts.append({
            "type": "structure_changed",
            "level": "warning",
            "title": t("dashboard.structure_change_title"),
            "message": t("dashboard.structure_change_msg", name=tc.table_alias or tc.table_name),
            "target_id": tc.id,
            "table_config_id": tc.id,
            "target_name": tc.table_name,
            "created_at": tc.last_structure_check_at.isoformat() if tc.last_structure_check_at else None,
        })

    # 最近 7 天导入失败且未处理（import_status 不是 confirmed）
    failed_imports = []
    if table_ids:
        week_ago = _now_bjt() - timedelta(days=7)
        failed_imports = (
            db.query(ImportTaskLog)
            .filter(
                ImportTaskLog.validation_status == "failed",
                ImportTaskLog.import_status != "confirmed",
                ImportTaskLog.created_at >= week_ago,
                ImportTaskLog.table_config_id.in_(table_ids),
            )
            .order_by(ImportTaskLog.id.desc())
            .limit(5)
            .all()
        )
    for imp in failed_imports:
        tc = db.query(TableConfig).filter(TableConfig.id == imp.table_config_id).first()
        table_label = tc.table_alias or tc.table_name if tc else "未知表"
        alerts.append({
            "type": "import_failed",
            "level": "error",
            "title": t("dashboard.import_validation_fail_title"),
            "message": t("dashboard.import_fail_msg", file=imp.import_file_name, table=table_label, count=imp.failed_row_count),
            "target_id": imp.id,
            "table_config_id": imp.table_config_id,
            "target_name": imp.import_file_name,
            "created_at": imp.created_at.isoformat() if imp.created_at else None,
        })

    return alerts


@router.get("/trends")
def dashboard_trends(
    days: int = Query(7, ge=1, le=365),
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """操作趋势：每天的导出、导入、回写次数（限所选项目/目录）。"""
    pid, table_ids = _scoped_table_ids(db, user, project_id, folder_id)
    now = _now_bjt()
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

    # 预填数据
    day_list = []  # type: List[Dict[str, Any]]
    for i in range(days):
        d = start + timedelta(days=i)
        day_list.append({
            "date": d.strftime("%m-%d"),
            "export": 0,
            "import": 0,
            "writeback": 0,
        })

    if not table_ids:
        return day_list

    date_idx = {d["date"]: i for i, d in enumerate(day_list)}

    def _trend_rows(model):
        return (
            db.query(
                func.strftime("%m-%d", model.created_at).label("day"),
                func.count(model.id).label("cnt"),
            )
            .filter(
                model.created_at >= start,
                model.table_config_id.in_(table_ids),
            )
            .group_by("day")
            .all()
        )

    for row in _trend_rows(TemplateExportLog):
        if row.day in date_idx:
            day_list[date_idx[row.day]]["export"] = row.cnt
    for row in _trend_rows(ImportTaskLog):
        if row.day in date_idx:
            day_list[date_idx[row.day]]["import"] = row.cnt
    for row in _trend_rows(WritebackLog):
        if row.day in date_idx:
            day_list[date_idx[row.day]]["writeback"] = row.cnt

    return day_list


@router.get("/datasource-health")
def datasource_health(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """各数据源最近连接测试状态（限所选项目）。"""
    pid = resolve_project_id(db, project_id)
    source_query = db.query(DatasourceConfig).filter(DatasourceConfig.is_deleted == 0)
    sources = _apply_datasource_scope(source_query, db, user, pid).order_by(DatasourceConfig.id).all()
    result = []
    for ds in sources:
        status = "untested"
        if ds.last_test_status == "success":
            status = "ok"
        elif ds.last_test_status and ds.last_test_status != "success":
            status = "error"

        result.append({
            "id": ds.id,
            "name": ds.datasource_name,
            "code": ds.datasource_code,
            "db_type": ds.db_type,
            "status": status,
            "last_test_status": ds.last_test_status,
            "last_test_message": ds.last_test_message,
            "last_test_at": ds.last_test_at.isoformat() if ds.last_test_at else None,
        })
    return result


@router.get("/top-tables")
def dashboard_top_tables(
    days: int = Query(7, ge=1, le=365),
    limit: int = Query(10, ge=1, le=50),
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """最近 N 天操作最频繁的表 Top N（限所选项目）。"""
    pid = resolve_project_id(db, project_id)
    now = _now_bjt()
    week_ago = now - timedelta(days=days)

    query = (
        _table_scoped_system_log_query(db, user, pid)
        .with_entities(
            SystemOperationLog.target_id,
            func.count(SystemOperationLog.id).label("op_count"),
        )
        .filter(SystemOperationLog.created_at >= week_ago)
    )
    rows = query.group_by(SystemOperationLog.target_id).order_by(func.count(SystemOperationLog.id).desc()).limit(limit).all()

    result = []
    for row in rows:
        tc = db.query(TableConfig).filter(TableConfig.id == row.target_id).first()
        table_name = tc.table_alias or tc.table_name if tc else "未知表"
        ds_name = None
        if tc:
            ds = db.query(DatasourceConfig).filter(DatasourceConfig.id == tc.datasource_id).first()
            ds_name = ds.datasource_name if ds else None
        result.append({
            "table_config_id": row.target_id,
            "table_name": table_name,
            "datasource_name": ds_name,
            "op_count": row.op_count,
        })
    return result


@router.get("/top-fields")
def dashboard_top_fields(
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(10, ge=1, le=50),
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """最近 N 天最常被修改的字段 Top N（从操作日志 JSON 中解析 changed_fields，限所选项目）。"""
    import json as _json
    pid = resolve_project_id(db, project_id)
    now = _now_bjt()
    start = now - timedelta(days=days)

    query = (
        _table_scoped_system_log_query(db, user, pid)
        .with_entities(SystemOperationLog.operation_message)
        .filter(
            SystemOperationLog.created_at >= start,
            SystemOperationLog.operation_message.isnot(None),
        )
    )
    logs = query.all()

    field_counts: Dict[str, int] = {}
    for (msg,) in logs:
        if not msg:
            continue
        try:
            data = _json.loads(msg)
            for field in data.get("changed_fields", []):
                fname = field if isinstance(field, str) else str(field)
                field_counts[fname] = field_counts.get(fname, 0) + 1
        except (_json.JSONDecodeError, TypeError, AttributeError):
            continue

    sorted_fields = sorted(field_counts.items(), key=lambda x: -x[1])[:limit]
    return [{"field": f, "count": c} for f, c in sorted_fields]
