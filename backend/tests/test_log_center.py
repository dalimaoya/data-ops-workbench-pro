"""Smoke tests for log-center query behavior."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldChangeLog,
    ImportTaskLog,
    ProjectFolder,
    ProjectResourceBinding,
    ScheduledTask,
    SystemOperationLog,
    TableConfig,
    TaskExecutionLog,
    TemplateExportLog,
    UserAccount,
    WritebackLog,
)
from app.services.log_center import (
    list_import_task_logs,
    list_system_operation_logs,
    list_task_execution_logs,
    list_template_export_logs,
    list_writeback_field_changes,
    list_writeback_logs,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_system_logs_filter_by_target_and_scope():
    with tempfile.TemporaryDirectory() as tmp:
        session_factory = _session_factory(Path(tmp))
        db = session_factory()
        try:
            db.add_all([
                SystemOperationLog(
                    operation_module="数据维护",
                    operation_type="清空表",
                    target_name="orders_2026",
                    operation_status="success",
                    operation_message="清空表 orders_2026",
                    operator_user="admin",
                ),
                SystemOperationLog(
                    operation_module="平台备份",
                    operation_type="创建备份",
                    target_name="data-ops-backup-demo.zip",
                    operation_status="success",
                    operation_message="创建平台备份",
                    operator_user="admin",
                ),
                SystemOperationLog(
                    operation_module="数据维护",
                    operation_type="在线编辑",
                    target_name="orders_2026",
                    operation_status="success",
                    operation_message="在线编辑 1 行",
                    operator_user="operator1",
                ),
            ])
            db.commit()

            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            result = list_system_operation_logs(
                db,
                admin,
                operation_module=None,
                operation_type=None,
                target_name="orders",
                operator_user=None,
                operation_status=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert result["total"] == 2
            assert {item["operation_type"] for item in result["items"]} == {"清空表", "在线编辑"}

            operator = UserAccount(username="operator1", password_hash="x", role="operator", status="enabled")
            scoped = list_system_operation_logs(
                db,
                operator,
                operation_module=None,
                operation_type=None,
                target_name="orders",
                operator_user=None,
                operation_status=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert scoped["total"] == 1
            assert scoped["items"][0]["operator_user"] == "operator1"
        finally:
            db.close()


def test_system_logs_filter_failed_form_fill_audit():
    with tempfile.TemporaryDirectory() as tmp:
        session_factory = _session_factory(Path(tmp))
        db = session_factory()
        try:
            project = ensure_default_project(db)
            db.add_all([
                SystemOperationLog(
                    project_id=project.id,
                    operation_module="填报管理",
                    operation_type="审核通过",
                    target_id=101,
                    target_code="SUB_AUDIT_FAILED",
                    target_name="月度经营填报",
                    operation_status="failed",
                    operation_message="审核通过失败：无权操作该项目文件夹范围",
                    operator_user="filler1",
                ),
                SystemOperationLog(
                    project_id=project.id,
                    operation_module="填报管理",
                    operation_type="提交填报数据",
                    target_id=102,
                    target_code="SUB_AUDIT_SUCCESS",
                    target_name="月度经营填报",
                    operation_status="success",
                    operation_message="提交成功",
                    operator_user="filler1",
                ),
                SystemOperationLog(
                    project_id=project.id,
                    operation_module="数据维护",
                    operation_type="在线编辑",
                    target_id=201,
                    target_code="ROW_FAILED",
                    target_name="orders_2026",
                    operation_status="failed",
                    operation_message="在线编辑失败",
                    operator_user="ops1",
                ),
            ])
            db.commit()

            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            result = list_system_operation_logs(
                db,
                admin,
                project_id=project.id,
                operation_module="填报管理",
                operation_type=None,
                target_name=None,
                operator_user=None,
                operation_status="failed",
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )

            assert result["total"] == 1
            item = result["items"][0]
            assert item["operation_module"] == "填报管理"
            assert item["operation_type"] == "审核通过"
            assert item["operation_status"] == "failed"
            assert item["target_code"] == "SUB_AUDIT_FAILED"
            assert "无权操作该项目文件夹范围" in item["operation_message"]
        finally:
            db.close()


def test_writeback_logs_filter_by_batch_no():
    with tempfile.TemporaryDirectory() as tmp:
        session_factory = _session_factory(Path(tmp))
        db = session_factory()
        try:
            datasource = DatasourceConfig(
                datasource_code="LOG_DS",
                datasource_name="Log Datasource",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted="",
                status="enabled",
            )
            db.add(datasource)
            db.flush()
            table = TableConfig(
                table_config_code="LOG_TABLE",
                datasource_id=datasource.id,
                table_name="orders",
                primary_key_fields="id",
                status="enabled",
            )
            db.add(table)
            db.flush()
            db.add_all([
                WritebackLog(
                    writeback_batch_no="WB_202605270001_AAAA",
                    table_config_id=table.id,
                    datasource_id=datasource.id,
                    backup_version_no="BK_AAAA",
                    total_row_count=1,
                    success_row_count=1,
                    failed_row_count=0,
                    writeback_status="success",
                    operator_user="admin",
                ),
                WritebackLog(
                    writeback_batch_no="WB_202605270002_BBBB",
                    table_config_id=table.id,
                    datasource_id=datasource.id,
                    backup_version_no="BK_BBBB",
                    total_row_count=1,
                    success_row_count=1,
                    failed_row_count=0,
                    writeback_status="success",
                    operator_user="admin",
                ),
            ])
            db.commit()

            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            result = list_writeback_logs(
                db,
                admin,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                writeback_status=None,
                writeback_batch_no="270001",
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert result["total"] == 1
            assert result["items"][0]["writeback_batch_no"] == "WB_202605270001_AAAA"
        finally:
            db.close()


def test_scheduler_logs_filter_by_task_type_and_admin_scope():
    with tempfile.TemporaryDirectory() as tmp:
        session_factory = _session_factory(Path(tmp))
        db = session_factory()
        try:
            health_task = ScheduledTask(
                name="每日健康巡检",
                type="health_check",
                schedule_json='{"type":"cron","hour":6,"minute":0}',
                enabled=1,
            )
            export_task = ScheduledTask(
                name="每日导出",
                type="data_export",
                schedule_json='{"type":"cron","hour":2,"minute":0}',
                enabled=1,
            )
            db.add_all([health_task, export_task])
            db.flush()
            db.add_all([
                TaskExecutionLog(
                    task_id=health_task.id,
                    status="success",
                    result_summary="Health check done: 1 ok, 0 errors",
                ),
                TaskExecutionLog(
                    task_id=export_task.id,
                    status="failed",
                    error_message="No table_config_id in task config",
                ),
            ])
            db.commit()

            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            result = list_task_execution_logs(
                db,
                admin,
                task_name=None,
                task_type="data_export",
                status="failed",
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert result["total"] == 1
            assert result["items"][0]["task_name"] == "每日导出"
            assert result["items"][0]["task_type"] == "data_export"

            operator = UserAccount(username="operator1", password_hash="x", role="operator", status="enabled")
            scoped = list_task_execution_logs(
                db,
                operator,
                task_name=None,
                task_type=None,
                status=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert scoped == {"total": 0, "items": []}
        finally:
            db.close()


def test_table_logs_respect_project_folder_permissions_for_non_admin_users():
    with tempfile.TemporaryDirectory() as tmp:
        session_factory = _session_factory(Path(tmp))
        db = session_factory()
        try:
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            folder_a = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="住建局",
                folder_type="data",
                path="/住建局",
            )
            folder_b = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="城管局",
                folder_type="data",
                path="/城管局",
            )
            user = UserAccount(id=501, username="log_ops", password_hash="x", role="operator", status="enabled")
            writeback_user = UserAccount(id=502, username="writeback_log_ops", password_hash="x", role="operator", status="enabled")
            db.add_all([folder_a, folder_b, user, writeback_user])
            db.flush()

            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="LOG_PERM_DS",
                datasource_name="Log Permission DS",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted="",
                status="enabled",
            )
            db.add(datasource)
            db.flush()
            table_a = TableConfig(
                project_id=project.id,
                table_config_code="LOG_PERM_TABLE_A",
                datasource_id=datasource.id,
                table_name="log_table_a",
                table_alias="住建日志表",
                primary_key_fields="id",
                status="enabled",
            )
            table_b = TableConfig(
                project_id=project.id,
                table_config_code="LOG_PERM_TABLE_B",
                datasource_id=datasource.id,
                table_name="log_table_b",
                table_alias="城管日志表",
                primary_key_fields="id",
                status="enabled",
            )
            db.add_all([table_a, table_b])
            db.flush()
            db.add_all([
                ProjectResourceBinding(
                    project_id=project.id,
                    folder_id=folder_a.id,
                    resource_type="table_config",
                    resource_id=table_a.id,
                    display_name=table_a.table_alias,
                ),
                ProjectResourceBinding(
                    project_id=project.id,
                    folder_id=folder_b.id,
                    resource_type="table_config",
                    resource_id=table_b.id,
                    display_name=table_b.table_alias,
                ),
            ])
            db.add_all([
                TemplateExportLog(
                    project_id=project.id,
                    export_batch_no="EXPA",
                    table_config_id=table_a.id,
                    datasource_id=datasource.id,
                    export_type="all",
                    row_count=1,
                    field_count=1,
                    template_version=1,
                    operator_user=user.username,
                ),
                TemplateExportLog(
                    project_id=project.id,
                    export_batch_no="EXPB",
                    table_config_id=table_b.id,
                    datasource_id=datasource.id,
                    export_type="all",
                    row_count=1,
                    field_count=1,
                    template_version=1,
                    operator_user=user.username,
                ),
                ImportTaskLog(
                    project_id=project.id,
                    import_batch_no="IMPA",
                    table_config_id=table_a.id,
                    datasource_id=datasource.id,
                    import_file_name="a.xlsx",
                    operator_user=user.username,
                ),
                ImportTaskLog(
                    project_id=project.id,
                    import_batch_no="IMPB",
                    table_config_id=table_b.id,
                    datasource_id=datasource.id,
                    import_file_name="b.xlsx",
                    operator_user=user.username,
                ),
            ])
            db.flush()
            wb_a = WritebackLog(
                project_id=project.id,
                writeback_batch_no="WBA",
                table_config_id=table_a.id,
                datasource_id=datasource.id,
                total_row_count=1,
                success_row_count=1,
                failed_row_count=0,
                writeback_status="success",
                writeback_message="填报回写成功 1 行：提交 SUB_A",
                operator_user="other_ops",
            )
            wb_b = WritebackLog(
                project_id=project.id,
                writeback_batch_no="WBB",
                table_config_id=table_b.id,
                datasource_id=datasource.id,
                total_row_count=1,
                success_row_count=1,
                failed_row_count=0,
                writeback_status="success",
                writeback_message="填报回写成功 1 行：提交 SUB_B",
                operator_user="other_ops",
            )
            db.add_all([wb_a, wb_b])
            db.flush()
            db.add_all([
                FieldChangeLog(
                    writeback_log_id=wb_a.id,
                    row_pk_value="1",
                    field_name="name",
                    old_value="old",
                    new_value="new",
                    change_type="update",
                ),
                FieldChangeLog(
                    writeback_log_id=wb_b.id,
                    row_pk_value="2",
                    field_name="name",
                    old_value="old",
                    new_value="new",
                    change_type="update",
                ),
            ])
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(writeback_user.id),
                actions=["writeback"],
                operator="admin",
            )
            db.commit()

            export_logs = list_template_export_logs(
                db,
                user,
                project_id=project.id,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert {item["export_batch_no"] for item in export_logs["items"]} == {"EXPA"}

            import_logs = list_import_task_logs(
                db,
                user,
                project_id=project.id,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                validation_status=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert {item["import_batch_no"] for item in import_logs["items"]} == {"IMPA"}

            writeback_logs = list_writeback_logs(
                db,
                user,
                project_id=project.id,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                writeback_status=None,
                writeback_batch_no=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert {item["writeback_batch_no"] for item in writeback_logs["items"]} == {"WBA"}

            writeback_keyword_logs = list_writeback_logs(
                db,
                user,
                project_id=project.id,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                writeback_status=None,
                writeback_batch_no=None,
                keyword="SUB_A",
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert {item["writeback_batch_no"] for item in writeback_keyword_logs["items"]} == {"WBA"}

            writeback_only_logs = list_writeback_logs(
                db,
                writeback_user,
                project_id=project.id,
                datasource_id=None,
                table_name=None,
                operator_user=None,
                writeback_status=None,
                writeback_batch_no=None,
                start_time=None,
                end_time=None,
                page=1,
                page_size=20,
            )
            assert {item["writeback_batch_no"] for item in writeback_only_logs["items"]} == {"WBA"}

            field_changes = list_writeback_field_changes(
                db,
                user,
                writeback_log_id=wb_a.id,
                field_name=None,
                change_type=None,
                page=1,
                page_size=20,
            )
            assert field_changes["total"] == 1

            writeback_only_field_changes = list_writeback_field_changes(
                db,
                writeback_user,
                writeback_log_id=wb_a.id,
                field_name=None,
                change_type=None,
                page=1,
                page_size=20,
            )
            assert writeback_only_field_changes["total"] == 1

            try:
                list_writeback_field_changes(
                    db,
                    user,
                    writeback_log_id=wb_b.id,
                    field_name=None,
                    change_type=None,
                    page=1,
                    page_size=20,
                )
            except HTTPException as exc:
                assert exc.status_code == 404
            else:
                raise AssertionError("unauthorized writeback field changes should be hidden")
        finally:
            db.close()


if __name__ == "__main__":
    test_system_logs_filter_by_target_and_scope()
    test_system_logs_filter_failed_form_fill_audit()
    test_writeback_logs_filter_by_batch_no()
    test_scheduler_logs_filter_by_task_type_and_admin_scope()
    test_table_logs_respect_project_folder_permissions_for_non_admin_users()
