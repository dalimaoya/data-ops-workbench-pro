"""Project binding coverage for multi-table onboarding."""

from __future__ import annotations

import os
import sys
import tempfile
import asyncio
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    ProjectFolder,
    ProjectResourceBinding,
    ProjectSpace,
    SystemOperationLog,
    TableConfig,
    UserAccount,
)
from app.services import batch_manage_onboarding as onboarding_module
from app.services.batch_manage_onboarding import confirm_batch_tables
from app.services.project_memory import create_project_memory_entry
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_batch_confirm_persists_project_folder_binding_and_audit_project():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_list_columns = onboarding_module.list_columns
        try:
            project = ProjectSpace(
                project_code="PROJECT_BATCH",
                project_name="项目化纳管",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="运营目录",
                folder_type="data",
                path="/运营目录",
            )
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="BATCH_PROJECT_SQLITE",
                datasource_name="Batch Project SQLite",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted=encrypt_password(""),
                status="enabled",
            )
            user = UserAccount(username="admin", password_hash="x", role="admin", status="enabled")
            db.add_all([folder, datasource, user])
            db.commit()

            def fake_list_columns(**kwargs):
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

            onboarding_module.list_columns = fake_list_columns
            body = SimpleNamespace(
                project_id=project.id,
                folder_id=folder.id,
                datasource_id=datasource.id,
                db_name=None,
                tables=[
                    SimpleNamespace(
                        table_name="project_orders",
                        display_name="项目订单",
                        primary_key="id",
                        fields=[
                            SimpleNamespace(
                                field_name="id",
                                field_alias="ID",
                                db_data_type="INTEGER",
                                field_order_no=1,
                                is_primary_key=1,
                                is_editable=0,
                                is_required=1,
                                is_system_field=0,
                                is_displayed=1,
                                include_in_export=1,
                                include_in_import=0,
                                enum_options_json=None,
                                sample_value=None,
                                editable_roles=None,
                                remark=None,
                            ),
                            SimpleNamespace(
                                field_name="name",
                                field_alias="名称",
                                db_data_type="TEXT",
                                field_order_no=2,
                                is_primary_key=0,
                                is_editable=1,
                                is_required=0,
                                is_system_field=0,
                                is_displayed=1,
                                include_in_export=1,
                                include_in_import=1,
                                enum_options_json=None,
                                sample_value="样例",
                                editable_roles=None,
                                remark=None,
                            ),
                        ],
                    )
                ],
            )

            result = confirm_batch_tables(body, db, user, datasource)
            assert result["data"]["created"] == 1
            table = db.query(TableConfig).filter(TableConfig.table_name == "project_orders").one()
            assert table.project_id == project.id

            binding = db.query(ProjectResourceBinding).filter(
                ProjectResourceBinding.resource_type == "table_config",
                ProjectResourceBinding.resource_id == table.id,
            ).one()
            assert binding.project_id == project.id
            assert binding.folder_id == folder.id
            assert binding.display_name == "项目订单"

            log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_type == "多表纳管",
            ).one()
            assert log.project_id == project.id
            assert log.target_id == table.id
        finally:
            onboarding_module.list_columns = original_list_columns
            db.close()


def test_process_single_table_uses_project_memory_for_table_and_field_alias():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_list_columns = onboarding_module.list_columns
        original_fetch_sample_data = onboarding_module.fetch_sample_data
        try:
            project = ProjectSpace(
                project_code="PROJECT_MEMORY_BATCH",
                project_name="项目记忆纳管",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="部门目录",
                folder_type="data",
                path="/部门目录",
            )
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="BATCH_MEMORY_SQLITE",
                datasource_name="Batch Memory SQLite",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted=encrypt_password(""),
                status="enabled",
            )
            db.add_all([folder, datasource])
            db.flush()

            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="table_alias",
                key="project_orders",
                value="项目订单记忆",
                aliases=[],
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="dept_code",
                value="部门编码",
                aliases=["部门代码"],
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            db.commit()

            def fake_list_columns(**kwargs):
                return [
                    {
                        "field_name": "id",
                        "db_data_type": "INTEGER",
                        "is_primary_key": True,
                        "ordinal_position": 1,
                    },
                    {
                        "field_name": "dept_code",
                        "db_data_type": "TEXT",
                        "is_primary_key": False,
                        "ordinal_position": 2,
                    },
                ]

            def fake_fetch_sample_data(**kwargs):
                return ["id", "dept_code"], [(1, "D001")]

            onboarding_module.list_columns = fake_list_columns
            onboarding_module.fetch_sample_data = fake_fetch_sample_data

            result = asyncio.run(onboarding_module.process_single_table(
                datasource,
                "project_orders",
                50,
                db,
                True,
                set(),
                datasource.database_name,
                project.id,
                folder.id,
            ))

            assert result["status"] == "success"
            assert result["table_display_name"] == "项目订单记忆"
            assert "project_memory" in result["engine"]
            dept_recommendations = result["ai_suggestions"]["dept_code"]
            assert dept_recommendations[0]["property"] == "display_name"
            assert dept_recommendations[0]["value"] == "部门编码"
            assert dept_recommendations[0]["source"] == "project_memory"
        finally:
            onboarding_module.list_columns = original_list_columns
            onboarding_module.fetch_sample_data = original_fetch_sample_data
            db.close()


if __name__ == "__main__":
    test_batch_confirm_persists_project_folder_binding_and_audit_project()
    test_process_single_table_uses_project_memory_for_table_and_field_alias()
