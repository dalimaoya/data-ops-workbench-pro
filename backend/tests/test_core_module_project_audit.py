"""Core module audit logs should keep project attribution."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldConfig,
    ProjectResourceBinding,
    ProjectSpace,
    SystemOperationLog,
    TableConfig,
    UserAccount,
    UserDatasourcePermission,
)
from app.plugins.plugin_data_compare import routers as data_compare_router
from app.plugins.plugin_data_mask.routers import MaskRuleConfig, MaskRuleUpdate, update_mask_config
from app.plugins.plugin_sql_console import routers as sql_console_router
from app.routers import datasource as datasource_router
from app.services import table_config_actions
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_core_resources(db):
    project = ensure_default_project(db)
    admin = UserAccount(
        id=1,
        username="admin",
        password_hash="x",
        role="superadmin",
        status="enabled",
    )
    datasource = DatasourceConfig(
        project_id=project.id,
        datasource_code="AUDIT_DS",
        datasource_name="Audit Datasource",
        db_type="sqlite",
        host=":memory:",
        port=0,
        database_name=":memory:",
        username="ops",
        password_encrypted=encrypt_password(""),
        status="enabled",
    )
    db.add_all([admin, datasource])
    db.flush()

    table = TableConfig(
        project_id=project.id,
        table_config_code="AUDIT_TABLE",
        datasource_id=datasource.id,
        table_name="audit_table",
        table_alias="审计表",
        primary_key_fields="id",
        status="enabled",
        structure_version_hash="old-hash",
    )
    db.add(table)
    db.flush()
    db.add(FieldConfig(
        table_config_id=table.id,
        field_name="name",
        field_alias="名称",
        db_data_type="TEXT",
        is_displayed=1,
        field_order_no=1,
    ))
    db.commit()
    return project, admin, datasource, table


def _remote_columns():
    return [
        {
            "field_name": "id",
            "db_data_type": "INTEGER",
            "is_primary_key": True,
            "ordinal_position": 1,
        },
        {
            "field_name": "name",
            "db_data_type": "TEXT",
            "is_primary_key": False,
            "ordinal_position": 2,
        },
    ]


def test_table_structure_and_sync_audit_logs_keep_project_id():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_list_columns = table_config_actions.list_columns
        original_fetch_sample_data = table_config_actions.fetch_sample_data
        try:
            project, admin, _, table = _seed_core_resources(db)

            def fake_list_columns(**_kwargs):
                return _remote_columns()

            def fake_fetch_sample_data(**_kwargs):
                return ["id", "name"], [[1, "demo"]]

            table_config_actions.list_columns = fake_list_columns
            table_config_actions.fetch_sample_data = fake_fetch_sample_data

            check_result = table_config_actions.check_managed_table_structure(table.id, db, admin)
            assert check_result.status == "changed"

            changed_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "纳管表配置",
                    SystemOperationLog.operation_type == "结构检测",
                    SystemOperationLog.operation_status == "warning",
                    SystemOperationLog.target_id == table.id,
                )
                .one()
            )
            assert changed_log.project_id == project.id

            sync_result = table_config_actions.sync_managed_table_fields(table.id, db, admin)
            assert sync_result["field_count"] == 2

            sync_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "纳管表配置",
                    SystemOperationLog.operation_type == "字段同步",
                    SystemOperationLog.operation_status == "success",
                    SystemOperationLog.target_id == table.id,
                )
                .one()
            )
            assert sync_log.project_id == project.id
        finally:
            table_config_actions.list_columns = original_list_columns
            table_config_actions.fetch_sample_data = original_fetch_sample_data
            db.close()


def test_datasource_connection_audit_log_keeps_project_id():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_test_connection = datasource_router.test_connection
        try:
            project, admin, datasource, _ = _seed_core_resources(db)

            def fake_test_connection(**_kwargs):
                return True, "ok"

            datasource_router.test_connection = fake_test_connection

            result = datasource_router.test_existing_datasource(datasource.id, db=db, user=admin)
            assert result.success is True

            test_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "数据源管理",
                    SystemOperationLog.operation_type == "测试连接",
                    SystemOperationLog.operation_status == "success",
                    SystemOperationLog.target_id == datasource.id,
                )
                .one()
            )
            assert test_log.project_id == project.id
        finally:
            datasource_router.test_connection = original_test_connection
            db.close()


def test_datasource_online_status_is_limited_to_requested_project():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_check_one_ds = datasource_router._check_one_ds
        try:
            project, admin, datasource, _ = _seed_core_resources(db)
            other_project = ProjectSpace(
                project_code="OTHER_AUDIT",
                project_name="Other Audit Project",
                project_type="operations",
                status="enabled",
                created_by="admin",
                updated_by="admin",
            )
            db.add(other_project)
            db.flush()
            other_datasource = DatasourceConfig(
                project_id=other_project.id,
                datasource_code="AUDIT_DS_OTHER",
                datasource_name="Other Audit Datasource",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted=encrypt_password(""),
                status="enabled",
            )
            db.add(other_datasource)
            db.commit()
            datasource_router._online_cache.clear()

            checked_ids: list[int] = []

            def fake_check_one_ds(ds_id, *_args):
                checked_ids.append(ds_id)
                return ds_id, True

            datasource_router._check_one_ds = fake_check_one_ds

            result = datasource_router.batch_online_status(project_id=project.id, db=db, user=admin)

            assert result["status"] == {str(datasource.id): True}
            assert checked_ids == [datasource.id]
            assert str(other_datasource.id) not in result["status"]
        finally:
            datasource_router._check_one_ds = original_check_one_ds
            datasource_router._online_cache.clear()
            db.close()


def test_data_mask_update_requires_table_edit_permission_and_logs_project_id():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, _, datasource, table = _seed_core_resources(db)
            root = ensure_project_root_folder(db, project.id)
            operator = UserAccount(
                id=202,
                username="mask_ops",
                password_hash="x",
                role="operator",
                status="enabled",
            )
            db.add(operator)
            db.flush()
            db.add(UserDatasourcePermission(user_id=operator.id, datasource_id=datasource.id))
            db.add(ProjectResourceBinding(
                project_id=project.id,
                folder_id=root.id,
                resource_type="table_config",
                resource_id=table.id,
                display_name=table.table_alias,
            ))
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=root.id,
                subject_type="user",
                subject_id=str(operator.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            body = MaskRuleUpdate(rules=[MaskRuleConfig(field_name="name", rule_type="name")])
            try:
                update_mask_config(table.id, body, db=db, user=operator)
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 403
            else:
                raise AssertionError("operator without edit permission should not update mask rules")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=root.id,
                subject_type="user",
                subject_id=str(operator.id),
                actions=["view", "edit"],
                operator="admin",
            )
            db.commit()

            result = update_mask_config(table.id, body, db=db, user=operator)
            assert result["success"] is True

            mask_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "数据脱敏",
                    SystemOperationLog.operation_type == "更新脱敏规则",
                    SystemOperationLog.target_id == table.id,
                )
                .one()
            )
            assert mask_log.project_id == project.id
        finally:
            db.close()


def test_sql_console_query_log_keeps_datasource_project_id():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, admin, datasource, _ = _seed_core_resources(db)

            result = sql_console_router.execute_sql(
                sql_console_router.ExecuteRequest(datasource_id=datasource.id, sql="SELECT 1 AS one"),
                db=db,
                user=admin,
            )

            assert result["rows"] == [["1"]]
            sql_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "SQL控制台",
                    SystemOperationLog.operation_type == "执行查询",
                    SystemOperationLog.target_id == datasource.id,
                )
                .one()
            )
            assert sql_log.project_id == project.id
        finally:
            db.close()


def test_data_compare_log_keeps_source_table_project_id():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_list_columns = data_compare_router.list_columns
        original_fetch_all = data_compare_router._fetch_all
        try:
            project, admin, datasource, table = _seed_core_resources(db)

            def fake_list_columns(*_args, **_kwargs):
                return [{"field_name": "id"}, {"field_name": "name"}]

            def fake_fetch_all(*_args, **_kwargs):
                return [(1, "same")]

            data_compare_router.list_columns = fake_list_columns
            data_compare_router._fetch_all = fake_fetch_all

            result = data_compare_router.run_compare(
                data_compare_router.CompareRequest(
                    source_ds_id=datasource.id,
                    source_table=table.table_name,
                    target_ds_id=datasource.id,
                    target_table=table.table_name,
                    key_fields=["id"],
                ),
                db=db,
                user=admin,
            )

            assert result["result"]["different_count"] == 0
            compare_log = (
                db.query(SystemOperationLog)
                .filter(
                    SystemOperationLog.operation_module == "数据对比",
                    SystemOperationLog.operation_type == "跨库对比",
                    SystemOperationLog.target_id == table.id,
                )
                .one()
            )
            assert compare_log.project_id == project.id
        finally:
            data_compare_router.list_columns = original_list_columns
            data_compare_router._fetch_all = original_fetch_all
            db.close()


if __name__ == "__main__":
    test_table_structure_and_sync_audit_logs_keep_project_id()
    test_datasource_connection_audit_log_keeps_project_id()
    test_datasource_online_status_is_limited_to_requested_project()
    test_data_mask_update_requires_table_edit_permission_and_logs_project_id()
    test_sql_console_query_log_keeps_datasource_project_id()
    test_data_compare_log_keeps_source_table_project_id()
    print("OK")
