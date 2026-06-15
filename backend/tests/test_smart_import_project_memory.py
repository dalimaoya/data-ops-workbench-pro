"""Project memory coverage for smart import matching and field mapping."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.ai.smart_import_engine import map_fields, match_tables
from app.database import Base
from app.models import FieldConfig, ProjectFolder, ProjectSpace, TableConfig
from app.services.project_memory import create_project_memory_entry


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_smart_import_uses_project_memory_for_table_and_field_mapping():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project = ProjectSpace(
                project_code="SMART_IMPORT_MEMORY",
                project_name="智能导入记忆",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            folder = ProjectFolder(
                project_id=project.id,
                folder_name="导入目录",
                folder_type="data",
                path="/导入目录",
            )
            table = TableConfig(
                project_id=project.id,
                table_config_code="SMART_IMPORT_ORDERS",
                datasource_id=1,
                table_name="project_orders",
                table_alias="项目订单",
                primary_key_fields="id",
                status="enabled",
            )
            db.add_all([folder, table])
            db.flush()

            db.add_all([
                FieldConfig(
                    table_config_id=table.id,
                    field_name="id",
                    field_alias="ID",
                    db_data_type="INTEGER",
                    field_order_no=1,
                    is_primary_key=1,
                    include_in_import=0,
                ),
                FieldConfig(
                    table_config_id=table.id,
                    field_name="dept_code",
                    field_alias="组织编码",
                    db_data_type="TEXT",
                    field_order_no=2,
                    include_in_import=1,
                ),
                FieldConfig(
                    table_config_id=table.id,
                    field_name="report_date",
                    field_alias="统计日期",
                    db_data_type="DATE",
                    field_order_no=3,
                    include_in_import=1,
                ),
            ])
            db.flush()

            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="table_alias",
                key="project_orders",
                value="接待订单表",
                aliases=["订单填报表"],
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
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder.id,
                memory_type="import_mapping",
                key="报送时间",
                value='{"target_field": "report_date"}',
                aliases=[],
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            db.commit()

            table_matches = match_tables(
                [{
                    "table_index": 0,
                    "title_guess": "订单填报表",
                    "headers": ["部门代码", "报送时间"],
                    "preview_rows": [["D001", "2026-06-07"]],
                    "parseable": True,
                }],
                db,
                use_ai=False,
                project_id=project.id,
                folder_id=folder.id,
            )
            assert table_matches[0]["candidates"][0]["table_config_id"] == table.id
            assert "项目记忆匹配" in table_matches[0]["candidates"][0]["match_reason"]

            mappings = map_fields(
                ["部门代码", "报送时间"],
                table.id,
                db,
                use_ai=False,
                project_id=project.id,
                folder_id=folder.id,
            )
            by_source = {item["source_column"]: item for item in mappings}
            assert by_source["部门代码"]["target_field"] == "dept_code"
            assert by_source["部门代码"]["match_type"] == "project_memory"
            assert by_source["报送时间"]["target_field"] == "report_date"
            assert by_source["报送时间"]["match_type"] == "project_memory"
        finally:
            db.close()


if __name__ == "__main__":
    test_smart_import_uses_project_memory_for_table_and_field_mapping()
