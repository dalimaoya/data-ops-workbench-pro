"""Dashboard project and table-scope coverage."""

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
    ProjectFolder,
    ProjectResourceBinding,
    SystemOperationLog,
    TableConfig,
    UserAccount,
)
from app.routers.dashboard import dashboard_top_fields, dashboard_top_tables, recent_operations
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_dashboard_table_stats_ignore_non_table_system_log_target_id_collisions():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ensure_default_project(db)
            root = ensure_project_root_folder(db, project.id)
            folder = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="统计目录",
                folder_type="data",
                path="/统计目录",
            )
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="DASH_DS",
                datasource_name="Dashboard DS",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="ops",
                password_encrypted="",
                status="enabled",
            )
            operator = UserAccount(
                id=301,
                username="dash_operator",
                password_hash="x",
                role="operator",
                status="enabled",
            )
            db.add_all([folder, datasource, operator])
            db.flush()
            table = TableConfig(
                project_id=project.id,
                table_config_code="DASH_TABLE",
                datasource_id=datasource.id,
                table_name="dash_table",
                table_alias="首页统计表",
                primary_key_fields="id",
                status="enabled",
            )
            db.add(table)
            db.flush()
            db.add(ProjectResourceBinding(
                project_id=project.id,
                folder_id=folder.id,
                resource_type="table_config",
                resource_id=table.id,
                display_name=table.table_alias,
            ))
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(operator.id),
                actions=["view"],
                operator="admin",
            )
            db.flush()
            db.add_all([
                SystemOperationLog(
                    project_id=project.id,
                    operation_module="数据维护",
                    operation_type="在线编辑",
                    target_id=table.id,
                    target_name=table.table_name,
                    operation_status="success",
                    operation_message='{"changed_fields":["real_field"]}',
                    operator_user="admin",
                ),
                SystemOperationLog(
                    project_id=project.id,
                    operation_module="用户管理",
                    operation_type="编辑用户",
                    target_id=table.id,
                    target_name="撞 ID 用户",
                    operation_status="success",
                    operation_message='{"changed_fields":["leaked_field"]}',
                    operator_user="admin",
                ),
            ])
            db.commit()

            recent = recent_operations(user=operator, db=db)
            assert [item["operation_module"] for item in recent] == ["数据维护"]

            top_tables = dashboard_top_tables(days=30, limit=10, user=operator, db=db)
            assert len(top_tables) == 1
            assert top_tables[0]["table_config_id"] == table.id
            assert top_tables[0]["op_count"] == 1

            top_fields = dashboard_top_fields(days=30, limit=10, user=operator, db=db)
            assert top_fields == [{"field": "real_field", "count": 1}]
        finally:
            db.close()


if __name__ == "__main__":
    test_dashboard_table_stats_ignore_non_table_system_log_target_id_collisions()
