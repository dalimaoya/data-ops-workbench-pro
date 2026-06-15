"""Project memory coverage for lightweight field/form recognition."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import DatasourceConfig, FieldConfig, ProjectFolder, ProjectSpace, UserAccount
from app.routers.ai_suggest import SimpleFieldInput, SimpleFieldSuggestRequest, field_suggest_simple
from app.services import table_config_actions as table_actions_module
from app.services.project_memory import create_project_memory_entry
from app.services.table_config_actions import create_managed_table
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_project(db):
    project = ProjectSpace(
        project_code="PROJECT_FORM_MEMORY",
        project_name="表单识别项目",
        project_type="operations",
        status="enabled",
    )
    db.add(project)
    db.flush()
    folder = ProjectFolder(
        project_id=project.id,
        folder_name="填报目录",
        folder_type="data",
        path="/填报目录",
    )
    db.add(folder)
    db.flush()
    return project, folder


def test_simple_field_suggest_uses_project_memory():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder = _seed_project(db)
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="FORM_MEMORY_SIMPLE",
                datasource_name="Form Memory Simple",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted=encrypt_password(""),
                status="enabled",
            )
            db.add(datasource)
            db.flush()
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="table_alias",
                key="gov_form",
                value="政务填报表",
                source_type="manual",
                confidence=1,
                status="confirmed",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="dept_code",
                value="部门编码",
                source_type="manual",
                confidence=1,
                status="confirmed",
            )
            db.commit()

            body = SimpleFieldSuggestRequest(
                datasource_id=datasource.id,
                folder_id=folder.id,
                table_name="gov_form",
                fields=[
                    SimpleFieldInput(name="dept_code", type="VARCHAR(32)"),
                    SimpleFieldInput(name="created_at", type="DATETIME"),
                ],
            )
            result = asyncio.run(field_suggest_simple(
                body,
                db,
                current_user=SimpleNamespace(username="admin"),
            ))

            data = result["data"]
            assert data["table_display_name"] == "政务填报表"
            assert data["table_source"] == "project_memory"
            assert "project_memory" in data["engine"]
            by_name = {item["field_name"]: item for item in data["suggestions"]}
            assert by_name["dept_code"]["display_name"] == "部门编码"
            assert by_name["dept_code"]["source"] == "project_memory"
            assert by_name["created_at"]["is_readonly"] is True
        finally:
            db.close()


def test_single_table_generation_uses_project_memory_aliases():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        original_list_columns = table_actions_module.list_columns
        original_fetch_sample_data = table_actions_module.fetch_sample_data
        try:
            project, folder = _seed_project(db)
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="FORM_MEMORY_SQLITE",
                datasource_name="Form Memory SQLite",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted=encrypt_password(""),
                status="enabled",
            )
            user = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            db.add_all([datasource, user])
            db.flush()
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="table_alias",
                key="gov_form",
                value="政务填报表",
                source_type="manual",
                confidence=1,
                status="confirmed",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="field_alias",
                key="dept_code",
                value="部门编码",
                source_type="manual",
                confidence=1,
                status="confirmed",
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
                        "db_data_type": "VARCHAR(32)",
                        "is_primary_key": False,
                        "ordinal_position": 2,
                        "column_comment": "数据库部门注释",
                    },
                ]

            def fake_fetch_sample_data(**kwargs):
                return ["id", "dept_code"], [(1, "D001")]

            table_actions_module.list_columns = fake_list_columns
            table_actions_module.fetch_sample_data = fake_fetch_sample_data

            body = SimpleNamespace(
                project_id=project.id,
                folder_id=folder.id,
                datasource_id=datasource.id,
                db_name=None,
                schema_name=None,
                table_name="gov_form",
                table_alias="",
                table_comment="数据库表注释",
                primary_key_fields="id",
                unique_key_fields=None,
                allow_export_current=1,
                allow_export_all=1,
                allow_import_writeback=1,
                allow_insert_rows=1,
                allow_delete_rows=1,
                template_reserved_blank_rows=200,
                backup_keep_count=3,
                strict_template_version=1,
                strict_field_order=1,
                remark=None,
            )
            result = create_managed_table(body, db, user)

            assert result.table_alias == "政务填报表"
            field = db.query(FieldConfig).filter(FieldConfig.field_name == "dept_code").one()
            assert field.field_alias == "部门编码"
        finally:
            table_actions_module.list_columns = original_list_columns
            table_actions_module.fetch_sample_data = original_fetch_sample_data
            db.close()


if __name__ == "__main__":
    test_simple_field_suggest_uses_project_memory()
    test_single_table_generation_uses_project_memory_aliases()
