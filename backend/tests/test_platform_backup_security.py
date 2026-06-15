"""Platform backup security and restore relation coverage."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    AIConfig,
    DatasourceConfig,
    FieldConfig,
    FormFillTask,
    FormSubmission,
    MappingTemplate,
    ProjectFolder,
    ProjectFolderPermission,
    ProjectForm,
    ProjectMemoryEntry,
    ProjectResourceBinding,
    ProjectSpace,
    TableConfig,
    UserAccount,
    UserDatasourcePermission,
)
from app.plugins.plugin_notification_push.routers import (
    NotificationChannel,
    NotificationSubscription,
)
from app.services import platform_backup_catalog, platform_backup_create, platform_backup_restore_flow
from app.services.form_fill import (
    get_form_submission,
    list_form_submissions,
    list_form_tasks,
    list_project_forms,
)
from app.services.platform_backup_restore_merge import restore_merge
from app.services.platform_backup_restore_overwrite import restore_overwrite


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _write_manifest_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps({
            "contents": {"platform_config": True, "users": True, "settings": True},
        }))


def test_platform_backup_excludes_raw_platform_db_and_redacts_secrets():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        original_backup_dir = platform_backup_create.BACKUP_DIR
        platform_backup_create.BACKUP_DIR = str(tmp_path / "platform_backups")
        try:
            datasource = DatasourceConfig(
                datasource_code="DS_BACKUP_SAFE",
                datasource_name="Backup Safe",
                db_type="mysql",
                host="127.0.0.1",
                port=3306,
                database_name="demo",
                username="ops",
                password_encrypted="real-secret",
                status="enabled",
            )
            db.add(datasource)
            db.flush()
            project = ProjectSpace(
                project_code="PROJ_BACKUP_SAFE",
                project_name="备份项目",
                default_datasource_id=datasource.id,
            )
            db.add(project)
            db.flush()
            datasource.project_id = project.id
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="默认目录",
                path="/",
            )
            db.add(folder)
            db.flush()
            table = TableConfig(
                project_id=project.id,
                table_config_code="TC_BACKUP_SAFE",
                datasource_id=datasource.id,
                table_name="orders",
                primary_key_fields="id",
            )
            db.add(table)
            db.flush()
            db.add(ProjectResourceBinding(
                project_id=project.id,
                folder_id=folder.id,
                resource_type="table_config",
                resource_id=table.id,
                display_name="订单表",
            ))
            db.add(ProjectFolderPermission(
                project_id=project.id,
                folder_id=folder.id,
                subject_type="role",
                subject_id="operator",
                actions_json=json.dumps(["view", "edit"], ensure_ascii=False),
                status="enabled",
            ))
            db.add(ProjectMemoryEntry(
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                memory_key="order_date",
                memory_value="订单日期",
                aliases_json=json.dumps(["下单日期"], ensure_ascii=False),
            ))
            form = ProjectForm(
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_code="FORM_BACKUP_SAFE",
                form_name="订单填报",
                form_schema_json=json.dumps({"fields": [{"field_name": "id"}]}, ensure_ascii=False),
                status="enabled",
            )
            db.add(form)
            db.flush()
            task = FormFillTask(
                project_id=project.id,
                form_id=form.id,
                task_code="FFT_BACKUP_SAFE",
                task_name="订单月报",
                target_folder_ids_json=json.dumps([folder.id], ensure_ascii=False),
                status="running",
            )
            db.add(task)
            db.flush()
            db.add(FormSubmission(
                project_id=project.id,
                task_id=task.id,
                form_id=form.id,
                folder_id=folder.id,
                submission_code="SUB_BACKUP_SAFE",
                submitter_user="ops",
                status="submitted",
                data_json=json.dumps({"id": 1}, ensure_ascii=False),
            ))
            db.add(FieldConfig(
                table_config_id=table.id,
                field_name="id",
                db_data_type="INT",
                field_order_no=1,
                sensitivity_level="high_sensitive",
            ))
            db.add(UserAccount(username="admin", password_hash="hash", role="superadmin", status="enabled"))
            db.add(AIConfig(api_key_encrypted="ai-secret", cloud_api_key_encrypted="cloud-secret"))
            db.add(NotificationChannel(
                channel_type="webhook",
                name="Webhook",
                config=json.dumps({"url": "https://example.test/hook", "secret": "signing-secret"}),
            ))
            db.commit()

            with patch("app.plugins.plugin_notification_push.routers.send_notification"):
                result = platform_backup_create.create_platform_backup(
                    SimpleNamespace(include_logs=False, include_backups=False, format="zip"),
                    db,
                    SimpleNamespace(username="admin"),
                )

            zip_path = Path(platform_backup_create.BACKUP_DIR) / result["data"]["filename"]
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                assert "platform.db" not in names
                manifest = json.loads(zf.read("manifest.json"))
                datasources = json.loads(zf.read("config/datasources.json"))
                settings = json.loads(zf.read("config/settings.json"))
                channels = json.loads(zf.read("config/notification_channels.json"))
                project_spaces = json.loads(zf.read("config/project_spaces.json"))
                project_permissions = json.loads(zf.read("config/project_folder_permissions.json"))
                project_memory = json.loads(zf.read("config/project_memory_entries.json"))
                project_forms = json.loads(zf.read("config/project_forms.json"))
                fill_tasks = json.loads(zf.read("config/form_fill_tasks.json"))
                submissions = json.loads(zf.read("config/form_submissions.json"))

            assert manifest["security"]["raw_platform_db_included"] is False
            assert manifest["contents"]["project_config"] is True
            assert manifest["contents"]["project_memory"] is True
            assert manifest["stats"]["project_spaces"] == 1
            assert manifest["stats"]["project_folder_permissions"] == 1
            assert manifest["stats"]["project_memory_entries"] == 1
            assert manifest["stats"]["project_forms"] == 1
            assert manifest["stats"]["form_fill_tasks"] == 1
            assert manifest["stats"]["form_submissions"] == 1
            assert datasources[0]["password_encrypted"] == "***"
            assert datasources[0]["project_id"] == project.id
            assert project_spaces[0]["project_code"] == "PROJ_BACKUP_SAFE"
            assert project_permissions[0]["subject_id"] == "operator"
            assert project_memory[0]["memory_value"] == "订单日期"
            assert project_forms[0]["form_code"] == "FORM_BACKUP_SAFE"
            assert fill_tasks[0]["task_code"] == "FFT_BACKUP_SAFE"
            assert submissions[0]["submission_code"] == "SUB_BACKUP_SAFE"
            assert settings["ai_config"][0]["api_key_encrypted"] == "***"
            assert settings["ai_config"][0]["cloud_api_key_encrypted"] == "***"
            channel_config = json.loads(channels[0]["config"])
            assert channel_config["url"] == "***"
            assert channel_config["secret"] == "***"
        finally:
            platform_backup_create.BACKUP_DIR = original_backup_dir
            db.close()


def test_platform_backup_catalog_hides_internal_pre_restore_archives():
    with tempfile.TemporaryDirectory() as tmp:
        backup_dir = Path(tmp)
        original_backup_dir = platform_backup_catalog.BACKUP_DIR
        platform_backup_catalog.BACKUP_DIR = str(backup_dir)
        try:
            public_name = "data-ops-backup-20260602-010203.zip"
            old_internal = "data-ops-backup-pre-restore-20260602-010204.zip"
            new_internal = "data-ops-internal-pre-restore-20260602-010205.zip"
            _write_manifest_zip(backup_dir / public_name)
            _write_manifest_zip(backup_dir / old_internal)
            _write_manifest_zip(backup_dir / new_internal)

            history = platform_backup_catalog.list_platform_backups()["data"]
            assert [item["filename"] for item in history] == [public_name]

            for hidden_name in (old_internal, new_internal):
                try:
                    platform_backup_catalog.resolve_backup_download(hidden_name)
                    raise AssertionError(f"{hidden_name} should not be downloadable")
                except HTTPException as exc:
                    assert exc.status_code == 404
        finally:
            platform_backup_catalog.BACKUP_DIR = original_backup_dir


def test_restore_rejects_zip_entries_outside_restore_dir():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        upload_dir = tmp_path / "uploads"
        backup_dir = tmp_path / "backups"
        upload_dir.mkdir()
        backup_dir.mkdir()
        malicious_name = "data-ops-backup-20260607-010203.zip"
        malicious_path = upload_dir / malicious_name
        with zipfile.ZipFile(malicious_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps({
                "app_version": "test",
                "contents": {},
                "checksums": {},
            }))
            zf.writestr("../outside.txt", "should-not-extract")

        original_upload_dir = platform_backup_restore_flow.UPLOAD_DIR
        original_backup_dir = platform_backup_restore_flow.BACKUP_DIR
        original_quick_backup = platform_backup_restore_flow.quick_backup_db
        platform_backup_restore_flow.UPLOAD_DIR = str(upload_dir)
        platform_backup_restore_flow.BACKUP_DIR = str(backup_dir)
        platform_backup_restore_flow.quick_backup_db = lambda path: Path(path).write_text("backup", encoding="utf-8")
        try:
            try:
                platform_backup_restore_flow.restore_platform_backup(
                    SimpleNamespace(backup_file=malicious_name, mode="merge", confirm=True),
                    db,
                )
                raise AssertionError("path traversal archive should be rejected")
            except HTTPException as exc:
                assert exc.status_code == 400
                assert "Invalid backup path" in str(exc.detail)
            assert not (tmp_path / "outside.txt").exists()
        finally:
            platform_backup_restore_flow.UPLOAD_DIR = original_upload_dir
            platform_backup_restore_flow.BACKUP_DIR = original_backup_dir
            platform_backup_restore_flow.quick_backup_db = original_quick_backup
            db.close()


def test_restore_merge_maps_backup_ids_to_current_ids():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            user = UserAccount(username="ops", password_hash="old", role="operator", status="enabled")
            project = ProjectSpace(
                project_code="PROJ_MERGE",
                project_name="Current Project",
            )
            db.add_all([user, project])
            db.flush()
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="经营数据",
                path="/经营数据",
            )
            db.add(folder)
            db.flush()
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="DS_MERGE",
                datasource_name="Current DS",
                db_type="mysql",
                host="127.0.0.1",
                port=3306,
                username="ops",
                password_encrypted="current-secret",
            )
            db.add(datasource)
            db.flush()
            table = TableConfig(
                project_id=project.id,
                table_config_code="TC_MERGE",
                datasource_id=datasource.id,
                table_name="orders",
                primary_key_fields="id",
            )
            channel = NotificationChannel(
                channel_type="webhook",
                name="Ops Webhook",
                config=json.dumps({"url": "https://current.test/hook", "secret": "current"}),
            )
            db.add_all([table, channel])
            db.commit()

            config_dir = tmp_path / "restore" / "config"
            config_dir.mkdir(parents=True)
            _write_json(config_dir / "project_spaces.json", [{
                "id": 10,
                "project_code": "PROJ_MERGE",
                "project_name": "Backup Project",
                "project_type": "operations",
                "status": "enabled",
                "default_datasource_id": 200,
            }])
            _write_json(config_dir / "project_folders.json", [{
                "id": 11,
                "project_id": 10,
                "parent_id": None,
                "folder_name": "经营数据",
                "folder_type": "data",
                "path": "/经营数据",
            }])
            _write_json(config_dir / "users.json", [{
                "id": 100,
                "username": "ops",
                "password_hash": "new",
                "role": "operator",
                "status": "enabled",
            }])
            _write_json(config_dir / "datasources.json", [{
                "id": 200,
                "project_id": 10,
                "datasource_code": "DS_MERGE",
                "datasource_name": "Backup DS",
                "db_type": "mysql",
                "host": "10.0.0.2",
                "port": 3306,
                "username": "backup",
                "password_encrypted": "***",
            }])
            _write_json(config_dir / "tables.json", [{
                "id": 300,
                "project_id": 10,
                "table_config_code": "TC_MERGE",
                "datasource_id": 200,
                "table_name": "orders",
                "primary_key_fields": "id",
            }])
            _write_json(config_dir / "fields.json", [{
                "id": 400,
                "table_config_id": 300,
                "field_name": "id",
                "db_data_type": "INT",
                "field_order_no": 1,
            }])
            _write_json(config_dir / "user_datasource_permissions.json", [{
                "id": 500,
                "user_id": 100,
                "datasource_id": 200,
            }])
            _write_json(config_dir / "user_plugin_permissions.json", [])
            _write_json(config_dir / "notification_channels.json", [{
                "id": 600,
                "channel_type": "webhook",
                "name": "Ops Webhook",
                "config": json.dumps({"url": "***", "secret": "***"}),
                "enabled": 1,
            }])
            _write_json(config_dir / "notification_subscriptions.json", [{
                "id": 700,
                "channel_id": 600,
                "event_type": "platform_backup",
            }])
            _write_json(config_dir / "mapping_templates.json", [{
                "id": 800,
                "template_name": "订单模板",
                "target_table_id": 300,
                "mappings_json": "[]",
            }])
            _write_json(config_dir / "project_folder_permissions.json", [{
                "id": 850,
                "project_id": 10,
                "folder_id": 11,
                "subject_type": "user",
                "subject_id": "100",
                "actions_json": json.dumps(["view", "edit"], ensure_ascii=False),
                "status": "enabled",
            }])
            _write_json(config_dir / "project_resource_bindings.json", [{
                "id": 900,
                "project_id": 10,
                "folder_id": 11,
                "resource_type": "table_config",
                "resource_id": 300,
                "display_name": "订单表",
            }])
            _write_json(config_dir / "project_memory_entries.json", [{
                "id": 901,
                "project_id": 10,
                "folder_id": 11,
                "memory_type": "field_alias",
                "memory_key": "dept_code",
                "memory_value": "部门编码",
                "aliases_json": json.dumps(["部门代码"], ensure_ascii=False),
            }])

            restore_merge(db, str(tmp_path / "restore"), {})

            db.refresh(project)
            assert project.project_name == "Backup Project"
            assert project.default_datasource_id == datasource.id
            assert datasource.project_id == project.id
            assert table.project_id == project.id

            field = db.query(FieldConfig).filter(FieldConfig.field_name == "id").one()
            assert field.table_config_id == table.id

            permission = db.query(UserDatasourcePermission).one()
            assert permission.user_id == user.id
            assert permission.datasource_id == datasource.id

            subscription = db.query(NotificationSubscription).one()
            assert subscription.channel_id == channel.id

            template = db.query(MappingTemplate).one()
            assert template.target_table_id == table.id

            binding = db.query(ProjectResourceBinding).one()
            assert binding.project_id == project.id
            assert binding.folder_id == folder.id
            assert binding.resource_id == table.id

            folder_permission = db.query(ProjectFolderPermission).one()
            assert folder_permission.project_id == project.id
            assert folder_permission.folder_id == folder.id
            assert folder_permission.subject_type == "user"
            assert folder_permission.subject_id == str(user.id)

            memory = db.query(ProjectMemoryEntry).one()
            assert memory.project_id == project.id
            assert memory.folder_id == folder.id
            assert memory.memory_value == "部门编码"
        finally:
            db.close()


def test_restore_merge_keeps_form_fill_chain_and_permissions_usable():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            writeback_user = UserAccount(
                username="writebacker",
                password_hash="old",
                role="operator",
                status="enabled",
            )
            project = ProjectSpace(
                project_code="PROJ_FILL_RESTORE",
                project_name="Current Fill Project",
            )
            db.add_all([writeback_user, project])
            db.flush()
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="住建局",
                folder_type="fill",
                path="/住建局",
            )
            db.add(folder)
            db.flush()
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="DS_FILL_RESTORE",
                datasource_name="Current Fill DS",
                db_type="mysql",
                host="127.0.0.1",
                port=3306,
                username="ops",
                password_encrypted="current-secret",
            )
            db.add(datasource)
            db.flush()
            table = TableConfig(
                project_id=project.id,
                table_config_code="TC_FILL_RESTORE",
                datasource_id=datasource.id,
                table_name="indicator_report",
                table_alias="指标报送",
                primary_key_fields="id",
            )
            db.add(table)
            db.commit()

            config_dir = tmp_path / "restore" / "config"
            config_dir.mkdir(parents=True)
            _write_json(config_dir / "project_spaces.json", [{
                "id": 1000,
                "project_code": "PROJ_FILL_RESTORE",
                "project_name": "Backup Fill Project",
                "project_type": "operations",
                "status": "enabled",
                "default_datasource_id": 1200,
            }])
            _write_json(config_dir / "project_folders.json", [{
                "id": 1100,
                "project_id": 1000,
                "parent_id": None,
                "folder_name": "住建局",
                "folder_type": "fill",
                "path": "/住建局",
            }])
            _write_json(config_dir / "users.json", [{
                "id": 910,
                "username": "writebacker",
                "password_hash": "new",
                "role": "operator",
                "status": "enabled",
            }])
            _write_json(config_dir / "datasources.json", [{
                "id": 1200,
                "project_id": 1000,
                "datasource_code": "DS_FILL_RESTORE",
                "datasource_name": "Backup Fill DS",
                "db_type": "mysql",
                "host": "10.0.0.5",
                "port": 3306,
                "username": "backup",
                "password_encrypted": "***",
            }])
            _write_json(config_dir / "tables.json", [{
                "id": 1300,
                "project_id": 1000,
                "table_config_code": "TC_FILL_RESTORE",
                "datasource_id": 1200,
                "table_name": "indicator_report",
                "table_alias": "指标报送",
                "primary_key_fields": "id",
            }])
            _write_json(config_dir / "project_forms.json", [{
                "id": 1400,
                "project_id": 1000,
                "folder_id": 1100,
                "table_config_id": 1300,
                "form_code": "FORM_FILL_RESTORE",
                "form_name": "指标填报表",
                "form_type": "single_table",
                "form_schema_json": json.dumps({"fields": [{"field_name": "id"}]}, ensure_ascii=False),
                "submit_mode": "review_writeback",
                "status": "enabled",
            }])
            _write_json(config_dir / "form_fill_tasks.json", [{
                "id": 1500,
                "project_id": 1000,
                "form_id": 1400,
                "task_code": "FFT_FILL_RESTORE",
                "task_name": "指标月报",
                "target_folder_ids_json": json.dumps([1100], ensure_ascii=False),
                "cycle_type": "monthly",
                "status": "running",
                "submit_policy": "per_folder",
            }])
            _write_json(config_dir / "form_submissions.json", [{
                "id": 1600,
                "project_id": 1000,
                "task_id": 1500,
                "form_id": 1400,
                "folder_id": 1100,
                "submission_code": "SUB_FILL_RESTORE",
                "submitter_user": "filler",
                "status": "approved",
                "data_json": json.dumps({"id": 1, "amount": 18}, ensure_ascii=False),
                "writeback_batch_no": "FFWB_BACKUP_001",
            }])
            _write_json(config_dir / "project_folder_permissions.json", [{
                "id": 1700,
                "project_id": 1000,
                "folder_id": 1100,
                "subject_type": "user",
                "subject_id": "910",
                "actions_json": json.dumps(["writeback"], ensure_ascii=False),
                "status": "enabled",
            }])
            _write_json(config_dir / "project_resource_bindings.json", [
                {
                    "id": 1800,
                    "project_id": 1000,
                    "folder_id": 1100,
                    "resource_type": "table_config",
                    "resource_id": 1300,
                    "display_name": "指标报送",
                },
                {
                    "id": 1801,
                    "project_id": 1000,
                    "folder_id": 1100,
                    "resource_type": "form",
                    "resource_id": 1400,
                    "display_name": "指标填报表",
                },
                {
                    "id": 1802,
                    "project_id": 1000,
                    "folder_id": 1100,
                    "resource_type": "form_task",
                    "resource_id": 1500,
                    "display_name": "指标月报",
                },
            ])

            restore_merge(db, str(tmp_path / "restore"), {})

            db.refresh(project)
            db.refresh(writeback_user)
            restored_form = db.query(ProjectForm).filter(ProjectForm.form_code == "FORM_FILL_RESTORE").one()
            restored_task = db.query(FormFillTask).filter(FormFillTask.task_code == "FFT_FILL_RESTORE").one()
            restored_submission = db.query(FormSubmission).filter(
                FormSubmission.submission_code == "SUB_FILL_RESTORE",
            ).one()

            assert project.project_name == "Backup Fill Project"
            assert project.default_datasource_id == datasource.id
            assert restored_form.project_id == project.id
            assert restored_form.folder_id == folder.id
            assert restored_form.table_config_id == table.id
            assert restored_task.project_id == project.id
            assert restored_task.form_id == restored_form.id
            assert json.loads(restored_task.target_folder_ids_json) == [folder.id]
            assert restored_submission.project_id == project.id
            assert restored_submission.task_id == restored_task.id
            assert restored_submission.form_id == restored_form.id
            assert restored_submission.folder_id == folder.id
            assert restored_submission.writeback_batch_no == "FFWB_BACKUP_001"

            form_binding = db.query(ProjectResourceBinding).filter(
                ProjectResourceBinding.resource_type == "form",
                ProjectResourceBinding.resource_id == restored_form.id,
            ).one()
            task_binding = db.query(ProjectResourceBinding).filter(
                ProjectResourceBinding.resource_type == "form_task",
                ProjectResourceBinding.resource_id == restored_task.id,
            ).one()
            assert form_binding.folder_id == folder.id
            assert task_binding.folder_id == folder.id

            folder_permission = db.query(ProjectFolderPermission).filter(
                ProjectFolderPermission.subject_type == "user",
                ProjectFolderPermission.subject_id == str(writeback_user.id),
            ).one()
            assert folder_permission.project_id == project.id
            assert folder_permission.folder_id == folder.id
            assert json.loads(folder_permission.actions_json) == ["writeback"]

            forms = list_project_forms(db, user=writeback_user, project_id=project.id)
            assert forms["total"] == 1
            assert forms["items"][0]["effective_actions"] == ["writeback"]

            tasks = list_form_tasks(db, user=writeback_user, project_id=project.id)
            assert tasks["total"] == 1
            assert tasks["items"][0]["target_folder_ids"] == [folder.id]
            assert tasks["items"][0]["effective_actions"] == ["writeback"]

            submissions = list_form_submissions(db, user=writeback_user, project_id=project.id)
            assert submissions["total"] == 1
            assert submissions["items"][0]["effective_actions"] == ["writeback"]
            assert submissions["items"][0]["writeback_batch_no"] == "FFWB_BACKUP_001"
            assert get_form_submission(db, user=writeback_user, submission_id=restored_submission.id).id == restored_submission.id
        finally:
            db.close()


def test_restore_overwrite_restores_project_space_and_memory():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            config_dir = tmp_path / "restore" / "config"
            config_dir.mkdir(parents=True)
            _write_json(config_dir / "project_spaces.json", [{
                "id": 10,
                "project_code": "PROJ_OVERWRITE",
                "project_name": "覆盖项目",
                "project_type": "operations",
                "status": "enabled",
                "default_datasource_id": 200,
            }])
            _write_json(config_dir / "project_folders.json", [{
                "id": 11,
                "project_id": 10,
                "parent_id": None,
                "folder_name": "根目录",
                "folder_type": "data",
                "path": "/",
            }])
            _write_json(config_dir / "datasources.json", [{
                "id": 200,
                "project_id": 10,
                "datasource_code": "DS_OVERWRITE",
                "datasource_name": "覆盖数据源",
                "db_type": "mysql",
                "host": "127.0.0.1",
                "port": 3306,
                "username": "ops",
                "password_encrypted": "***",
            }])
            _write_json(config_dir / "tables.json", [{
                "id": 300,
                "project_id": 10,
                "table_config_code": "TC_OVERWRITE",
                "datasource_id": 200,
                "table_name": "orders",
                "primary_key_fields": "id",
            }])
            _write_json(config_dir / "fields.json", [{
                "id": 400,
                "table_config_id": 300,
                "field_name": "id",
                "db_data_type": "INT",
                "field_order_no": 1,
            }])
            _write_json(config_dir / "project_resource_bindings.json", [{
                "id": 500,
                "project_id": 10,
                "folder_id": 11,
                "resource_type": "table_config",
                "resource_id": 300,
                "display_name": "订单表",
            }])
            _write_json(config_dir / "project_folder_permissions.json", [{
                "id": 550,
                "project_id": 10,
                "folder_id": 11,
                "subject_type": "role",
                "subject_id": "operator",
                "actions_json": json.dumps(["view"], ensure_ascii=False),
                "status": "enabled",
            }])
            _write_json(config_dir / "project_memory_entries.json", [{
                "id": 600,
                "project_id": 10,
                "folder_id": 11,
                "memory_type": "table_alias",
                "memory_key": "orders",
                "memory_value": "订单表",
            }])

            restore_overwrite(db, str(tmp_path / "restore"), {})

            project = db.query(ProjectSpace).filter(ProjectSpace.project_code == "PROJ_OVERWRITE").one()
            datasource = db.query(DatasourceConfig).one()
            table = db.query(TableConfig).one()
            memory = db.query(ProjectMemoryEntry).one()
            folder_permission = db.query(ProjectFolderPermission).one()

            assert project.id == 10
            assert datasource.project_id == project.id
            assert table.project_id == project.id
            assert memory.project_id == project.id
            assert memory.memory_value == "订单表"
            assert folder_permission.subject_id == "operator"
        finally:
            db.close()


if __name__ == "__main__":
    test_platform_backup_excludes_raw_platform_db_and_redacts_secrets()
    test_platform_backup_catalog_hides_internal_pre_restore_archives()
    test_restore_rejects_zip_entries_outside_restore_dir()
    test_restore_merge_maps_backup_ids_to_current_ids()
    test_restore_merge_keeps_form_fill_chain_and_permissions_usable()
    test_restore_overwrite_restores_project_space_and_memory()
