"""Log center endpoints: system/export/import/writeback log queries."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.log_center import (
    list_import_task_logs,
    list_system_log_modules as list_system_log_modules_service,
    list_system_operation_logs,
    list_task_execution_logs,
    list_template_export_logs,
    list_writeback_field_changes,
    list_writeback_logs as list_writeback_logs_service,
)
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/logs", tags=["日志中心"])


@router.get("/system/modules")
def list_system_log_modules(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """Return distinct system log modules for filter options."""
    return list_system_log_modules_service(db, user)


@router.get("/system")
def list_system_logs(
    project_id: Optional[int] = None,
    operation_module: Optional[str] = None,
    operation_type: Optional[str] = None,
    target_name: Optional[str] = None,
    operator_user: Optional[str] = None,
    operation_status: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """系统操作日志查询（支持按模块/类型/操作人/时间范围/状态筛选，分页）。"""
    return list_system_operation_logs(
        db,
        user,
        project_id=project_id,
        operation_module=operation_module,
        operation_type=operation_type,
        target_name=target_name,
        operator_user=operator_user,
        operation_status=operation_status,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


@router.get("/export")
def list_export_logs(
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    table_name: Optional[str] = None,
    operator_user: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """模板导出日志查询。"""
    return list_template_export_logs(
        db,
        user,
        project_id=project_id,
        datasource_id=datasource_id,
        table_name=table_name,
        operator_user=operator_user,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


@router.get("/import")
def list_import_logs(
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    table_name: Optional[str] = None,
    operator_user: Optional[str] = None,
    validation_status: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """模板导入日志查询。"""
    return list_import_task_logs(
        db,
        user,
        project_id=project_id,
        datasource_id=datasource_id,
        table_name=table_name,
        operator_user=operator_user,
        validation_status=validation_status,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


@router.get("/writeback")
def list_writeback_logs(
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    table_name: Optional[str] = None,
    operator_user: Optional[str] = None,
    writeback_status: Optional[str] = None,
    writeback_batch_no: Optional[str] = None,
    keyword: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """回写日志查询。"""
    return list_writeback_logs_service(
        db,
        user,
        project_id=project_id,
        datasource_id=datasource_id,
        table_name=table_name,
        operator_user=operator_user,
        writeback_status=writeback_status,
        writeback_batch_no=writeback_batch_no,
        keyword=keyword,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


@router.get("/scheduler")
def list_scheduler_logs(
    task_name: Optional[str] = None,
    task_type: Optional[str] = None,
    status: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """定时任务执行日志查询。"""
    return list_task_execution_logs(
        db,
        user,
        task_name=task_name,
        task_type=task_type,
        status=status,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


@router.get("/writeback/{writeback_log_id}/field-changes")
def list_field_changes(
    writeback_log_id: int,
    field_name: Optional[str] = None,
    change_type: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """查询某次回写的逐字段变更明细。"""
    return list_writeback_field_changes(
        db,
        user,
        writeback_log_id=writeback_log_id,
        field_name=field_name,
        change_type=change_type,
        page=page,
        page_size=page_size,
    )
