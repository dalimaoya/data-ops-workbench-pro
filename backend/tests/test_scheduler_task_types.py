"""Scheduler task type execution coverage."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    ExportTask,
    FieldConfig,
    HealthCheckResult,
    Notification,
    ProjectSpace,
    ScheduledTask,
    SystemOperationLog,
    TableConfig,
    TaskExecutionLog,
    UserAccount,
    _now_bjt,
)
from app.scheduler import engine as scheduler_engine
from app.routers.scheduler import _validate_task_config
from app.services.form_fill import create_form_task, create_project_form
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _install_temp_session(session_factory):
    original = scheduler_engine.SessionLocal
    scheduler_engine.SessionLocal = session_factory
    return original


def _add_admin(db):
    db.add(UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled"))
    db.commit()


def _add_sqlite_datasource(db, biz_db: Path):
    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE export_source (id INTEGER PRIMARY KEY, name TEXT)")
    raw.executemany("INSERT INTO export_source VALUES (?, ?)", [(1, "alpha"), (2, "beta")])
    raw.commit()
    raw.close()

    datasource = DatasourceConfig(
        datasource_code="SCH_SQLITE",
        datasource_name="Scheduler SQLite",
        db_type="sqlite",
        host="",
        port=0,
        database_name=str(biz_db),
        username="ops",
        password_encrypted=encrypt_password(""),
        status="enabled",
    )
    db.add(datasource)
    db.flush()
    return datasource


def _add_table_config(db, datasource_id: int):
    table = TableConfig(
        table_config_code="TC_SCH_EXPORT",
        datasource_id=datasource_id,
        table_name="export_source",
        table_alias="定时导出表",
        primary_key_fields="id",
        status="enabled",
    )
    db.add(table)
    db.flush()
    db.add_all([
        FieldConfig(
            table_config_id=table.id,
            field_name="id",
            db_data_type="INTEGER",
            field_order_no=1,
            is_primary_key=1,
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="name",
            db_data_type="TEXT",
            field_order_no=2,
            include_in_export=1,
        ),
    ])
    db.commit()
    return table


def _add_task(db, *, name: str, task_type: str, config_json: str | None = None):
    task = ScheduledTask(
        name=name,
        type=task_type,
        schedule_json='{"type":"interval","hours":1}',
        enabled=1,
        config_json=config_json,
    )
    db.add(task)
    db.commit()
    return task


def test_health_check_task_executes_and_records_result():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        session_factory = _session_factory(tmp_path)
        original_session = _install_temp_session(session_factory)
        db = session_factory()
        try:
            _add_admin(db)
            _add_sqlite_datasource(db, tmp_path / "biz.db")
            task = _add_task(db, name="健康巡检测试", task_type="health_check")

            scheduler_engine._execute_task(task.id)
            db.expire_all()

            refreshed = db.query(ScheduledTask).filter(ScheduledTask.id == task.id).one()
            exec_log = db.query(TaskExecutionLog).filter(TaskExecutionLog.task_id == task.id).one()
            assert refreshed.last_run is not None
            assert exec_log.status == "success"
            assert "1 ok, 0 errors" in exec_log.result_summary
            assert db.query(HealthCheckResult).count() == 1
        finally:
            scheduler_engine.SessionLocal = original_session
            db.close()


def test_platform_backup_task_executes_and_notifies_admin():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        session_factory = _session_factory(tmp_path)
        original_session = _install_temp_session(session_factory)
        db = session_factory()
        try:
            _add_admin(db)
            task = _add_task(
                db,
                name="平台备份测试",
                task_type="platform_backup",
                config_json='{"include_logs":true,"include_backups":false}',
            )

            from app.services import platform_backup_create

            original_create = platform_backup_create.create_platform_backup

            def fake_create(req, _db, current_user):
                assert req.include_logs is True
                assert req.include_backups is False
                assert current_user.username == "scheduler"
                return {"data": {"filename": "scheduler-backup.zip"}}

            platform_backup_create.create_platform_backup = fake_create
            try:
                scheduler_engine._execute_task(task.id)
            finally:
                platform_backup_create.create_platform_backup = original_create
            db.expire_all()

            exec_log = db.query(TaskExecutionLog).filter(TaskExecutionLog.task_id == task.id).one()
            assert exec_log.status == "success"
            assert "scheduler-backup.zip" in exec_log.result_summary
            assert db.query(SystemOperationLog).filter(SystemOperationLog.operation_module == "定时任务").count() == 1
            notification = db.query(Notification).one()
            assert notification.title == "平台备份已完成：平台备份测试"
            assert notification.related_url == "/platform-backup"
        finally:
            scheduler_engine.SessionLocal = original_session
            db.close()


def test_data_export_task_creates_export_task_and_triggers_worker():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        session_factory = _session_factory(tmp_path)
        original_session = _install_temp_session(session_factory)
        db = session_factory()
        try:
            _add_admin(db)
            project = ProjectSpace(
                project_code="SCH_EXPORT_PROJECT",
                project_name="定时导出项目",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            datasource = _add_sqlite_datasource(db, tmp_path / "biz.db")
            table = _add_table_config(db, datasource.id)
            datasource.project_id = project.id
            table.project_id = project.id
            db.commit()
            task = _add_task(
                db,
                name="数据导出测试",
                task_type="data_export",
                config_json=f'{{"table_config_id":{table.id}}}',
            )

            from app.services import data_export

            original_worker = data_export.run_async_export_task
            triggered = {}

            def fake_worker(**kwargs):
                triggered.update(kwargs)

            data_export.run_async_export_task = fake_worker
            try:
                scheduler_engine._execute_task(task.id)
            finally:
                data_export.run_async_export_task = original_worker
            db.expire_all()

            exec_log = db.query(TaskExecutionLog).filter(TaskExecutionLog.task_id == task.id).one()
            export_task = db.query(ExportTask).filter(ExportTask.table_config_id == table.id).one()
            assert exec_log.status == "success"
            assert export_task.operator_user == "scheduler"
            assert export_task.datasource_id == datasource.id
            assert triggered["task_id"] == export_task.task_id
            assert triggered["table_config_id"] == table.id
            assert triggered["operator_user"] == "scheduler"
            scheduler_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "定时任务",
                SystemOperationLog.operation_type == "执行任务",
                SystemOperationLog.target_id == task.id,
            ).one()
            assert scheduler_log.project_id == project.id
        finally:
            scheduler_engine.SessionLocal = original_session
            db.close()


def test_form_fill_reminder_task_notifies_pending_filler_and_admin():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        session_factory = _session_factory(tmp_path)
        original_session = _install_temp_session(session_factory)
        db = session_factory()
        try:
            _add_admin(db)
            admin = db.query(UserAccount).filter(UserAccount.username == "admin").one()
            filler = UserAccount(id=202, username="filler", password_hash="x", role="operator", status="enabled")
            db.add(filler)
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            from app.models import ProjectFolder
            folder = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="填报目录",
                folder_type="fill",
                path="/填报目录",
            )
            db.add(folder)
            db.flush()
            datasource = _add_sqlite_datasource(db, tmp_path / "form_fill_biz.db")
            table = _add_table_config(db, datasource.id)
            table.project_id = project.id
            db.commit()

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions=["view", "fill", "submit"],
                operator="admin",
            )
            form = create_project_form(
                db,
                user=admin,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="定时提醒表单",
                status="enabled",
            )
            create_form_task(
                db,
                user=admin,
                form_id=form.id,
                task_name="定时提醒任务",
                target_folder_ids=[folder.id],
                status="running",
                cycle_type="once",
                due_at=_now_bjt() + timedelta(hours=2),
            )
            task = _add_task(
                db,
                name="填报提醒测试",
                task_type="form_fill_reminder",
                config_json='{"due_within_hours":4,"include_overdue":true}',
            )

            scheduler_engine._execute_task(task.id)
            db.expire_all()

            exec_log = db.query(TaskExecutionLog).filter(TaskExecutionLog.task_id == task.id).one()
            assert exec_log.status == "success"
            assert "Form fill reminders: 1 tasks, 1 folders" in exec_log.result_summary
            assert "2 notifications, 0 suppressed" in exec_log.result_summary
            notifications = db.query(Notification).order_by(Notification.user_id.asc()).all()
            assert len(notifications) == 2
            assert {item.user_id for item in notifications} == {admin.id, filler.id}
            assert all("定时提醒任务" in item.title for item in notifications)
            assert all(item.related_url.startswith("/form-fill?tab=tasks&task_id=") for item in notifications)

            scheduler_engine._execute_task(task.id)
            db.expire_all()

            notifications = db.query(Notification).order_by(Notification.user_id.asc()).all()
            assert len(notifications) == 2
            exec_logs = (
                db.query(TaskExecutionLog)
                .filter(TaskExecutionLog.task_id == task.id)
                .order_by(TaskExecutionLog.id.asc())
                .all()
            )
            assert len(exec_logs) == 2
            assert "0 notifications, 2 suppressed" in exec_logs[-1].result_summary
        finally:
            scheduler_engine.SessionLocal = original_session
            db.close()


def test_data_export_task_config_validation_requires_existing_enabled_table():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            try:
                _validate_task_config(db, "data_export", {})
                raise AssertionError("missing table_config_id should be rejected")
            except HTTPException as exc:
                assert exc.status_code == 400
                assert "纳管表 ID" in exc.detail

            datasource = _add_sqlite_datasource(db, tmp_path / "biz.db")
            table = _add_table_config(db, datasource.id)
            _validate_task_config(db, "data_export", {"table_config_id": table.id})

            table.status = "disabled"
            db.commit()
            try:
                _validate_task_config(db, "data_export", {"table_config_id": table.id})
                raise AssertionError("disabled table should be rejected")
            except HTTPException as exc:
                assert exc.status_code == 400
                assert "不存在或未启用" in exc.detail

            _validate_task_config(db, "form_fill_reminder", {"due_within_hours": 24, "suppress_within_hours": 12})
            try:
                _validate_task_config(db, "form_fill_reminder", {"due_within_hours": 0})
                raise AssertionError("invalid reminder window should be rejected")
            except HTTPException as exc:
                assert exc.status_code == 400
                assert "提醒窗口" in exc.detail
            try:
                _validate_task_config(db, "form_fill_reminder", {"due_within_hours": 24, "suppress_within_hours": 0})
                raise AssertionError("invalid suppression window should be rejected")
            except HTTPException as exc:
                assert exc.status_code == 400
                assert "去重窗口" in exc.detail
        finally:
            db.close()


if __name__ == "__main__":
    test_health_check_task_executes_and_records_result()
    test_platform_backup_task_executes_and_notifies_admin()
    test_data_export_task_creates_export_task_and_triggers_worker()
    test_form_fill_reminder_task_notifies_pending_filler_and_admin()
    test_data_export_task_config_validation_requires_existing_enabled_table()
