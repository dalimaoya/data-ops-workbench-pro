"""Read-only delivery gate coverage."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    ExportTask,
    FormFillTask,
    FormSubmission,
    ImportTaskLog,
    ProjectFolder,
    ProjectFolderPermission,
    ProjectForm,
    ProjectMemoryEntry,
    ProjectSpace,
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    UserAccount,
    WritebackLog,
)
from tools.project_deliverable_gate import build_delivery_gate, render_gate_markdown


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _run_gate_cli(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    tool_path = Path(__file__).resolve().parents[1] / "tools" / "project_deliverable_gate.py"
    return subprocess.run(
        [sys.executable, str(tool_path), "--db", str(db_path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def _add_base_project(db):
    project = ProjectSpace(
        project_code="DEFAULT",
        project_name="默认项目",
        project_type="operations",
        status="enabled",
    )
    db.add(project)
    db.flush()
    root = ProjectFolder(project_id=project.id, folder_name="默认目录", folder_type="data", path="/")
    admin = UserAccount(username="admin", password_hash="redacted", role="superadmin", status="enabled")
    db.add_all([root, admin])
    db.flush()
    return project, root, admin


def test_gate_blocks_on_confirmation_without_treating_clear_plan_as_error():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        db = _session_factory(tmp_path)()
        try:
            _add_base_project(db)
            db.commit()

            gate = build_delivery_gate(db_path)
            assert gate["gate_status"] == "blocked_until_user_confirmation"
            assert gate["writes_database"] is False
            assert gate["plan"]["preflight_status"] == "clear"
            assert gate["plan"]["requires_user_confirmation"] is True
            markdown = render_gate_markdown(gate)
            assert "blocked_until_user_confirmation" in markdown
            assert "password_hash" not in markdown

            conflict_result = _run_gate_cli(db_path, "--fail-on-conflict")
            assert conflict_result.returncode == 0
            blocked_result = _run_gate_cli(db_path, "--fail-on-blocked")
            assert blocked_result.returncode == 1
        finally:
            db.close()


def test_gate_reports_plan_conflict_separately():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        db = _session_factory(tmp_path)()
        try:
            project, _root, _admin = _add_base_project(db)
            db.add_all([
                ProjectFolder(project_id=project.id, folder_name="住建局", folder_type="fill", path="/住建局"),
                UserAccount(
                    username="codex_no_scope",
                    password_hash="redacted",
                    role="operator",
                    status="disabled",
                ),
                ProjectMemoryEntry(
                    project_id=project.id,
                    memory_type="field_alias",
                    memory_key="dept_code",
                    memory_value="部门编码",
                    aliases_json="[]",
                    source_type="manual",
                    confidence=1,
                    status="draft",
                ),
            ])
            db.commit()

            gate = build_delivery_gate(db_path)
            assert gate["gate_status"] == "conflict"
            result = _run_gate_cli(db_path, "--fail-on-conflict")
            assert result.returncode == 1
        finally:
            db.close()


def test_gate_ready_when_all_projectized_samples_exist():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        db = _session_factory(tmp_path)()
        try:
            project, root, _admin = _add_base_project(db)
            folder_a = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="住建局",
                folder_type="fill",
                path="/住建局",
            )
            folder_b = ProjectFolder(
                project_id=project.id,
                parent_id=root.id,
                folder_name="城管局",
                folder_type="fill",
                path="/城管局",
            )
            filler = UserAccount(username="filler", password_hash="x", role="operator", status="enabled")
            db.add_all([folder_a, folder_b, filler])
            db.flush()
            db.add(ProjectFolderPermission(
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions_json=json.dumps(["view", "fill", "submit"], ensure_ascii=False),
                status="enabled",
            ))
            db.add(ProjectMemoryEntry(
                project_id=project.id,
                folder_id=folder_a.id,
                memory_type="field_alias",
                memory_key="dept_code",
                memory_value="部门编码",
                aliases_json="[]",
                source_type="manual",
                confidence=1,
                status="confirmed",
            ))
            datasource = DatasourceConfig(
                project_id=project.id,
                datasource_code="DS_GATE",
                datasource_name="门禁数据源",
                db_type="sqlite",
                host=":memory:",
                port=0,
                database_name=":memory:",
                username="",
                password_encrypted="",
                status="enabled",
            )
            table = TableConfig(
                project_id=project.id,
                table_config_code="TC_GATE",
                datasource_id=1,
                table_name="indicator_report",
                table_alias="指标报送",
                primary_key_fields="id",
                status="enabled",
            )
            db.add_all([datasource, table])
            db.flush()
            table.datasource_id = datasource.id
            form = ProjectForm(
                project_id=project.id,
                folder_id=folder_a.id,
                table_config_id=table.id,
                form_code="FORM_GATE",
                form_name="门禁表单",
                form_type="single_table",
                form_schema_json="{}",
                submit_mode="review_writeback",
                status="enabled",
            )
            db.add(form)
            db.flush()
            task = FormFillTask(
                project_id=project.id,
                form_id=form.id,
                task_code="TASK_GATE",
                task_name="门禁任务",
                target_folder_ids_json=json.dumps([folder_a.id, folder_b.id]),
                cycle_type="once",
                status="running",
            )
            db.add(task)
            db.flush()
            db.add(FormSubmission(
                project_id=project.id,
                task_id=task.id,
                form_id=form.id,
                folder_id=folder_a.id,
                submission_code="SUB_GATE",
                submitter_user="filler",
                status="submitted",
                data_json="{}",
            ))
            db.add(TableBackupVersion(
                project_id=project.id,
                backup_version_no="TB_GATE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                backup_table_name="indicator_report_backup",
                source_table_name="indicator_report",
                trigger_type="manual",
                record_count=1,
                storage_status="valid",
                operator_user="admin",
            ))
            db.add(SystemOperationLog(
                project_id=project.id,
                operation_type="验收",
                operation_module="填报管理",
                operation_status="success",
                operator_user="admin",
            ))
            db.add(ExportTask(
                project_id=project.id,
                task_id="EXP_GATE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                export_type="all",
                status="completed",
                operator_user="admin",
            ))
            db.add(ImportTaskLog(
                project_id=project.id,
                import_batch_no="IMP_GATE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                import_file_name="gate.xlsx",
                validation_status="passed",
                import_status="ready",
                operator_user="admin",
            ))
            db.add(WritebackLog(
                project_id=project.id,
                writeback_batch_no="WB_GATE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                total_row_count=1,
                writeback_status="success",
                operator_user="admin",
            ))
            db.commit()

            gate = build_delivery_gate(db_path)
            assert gate["gate_status"] == "ready"
            result = _run_gate_cli(db_path, "--fail-on-blocked", "--format", "json")
            assert result.returncode == 0
            assert json.loads(result.stdout)["gate_status"] == "ready"
        finally:
            db.close()


if __name__ == "__main__":
    test_gate_blocks_on_confirmation_without_treating_clear_plan_as_error()
    test_gate_reports_plan_conflict_separately()
    test_gate_ready_when_all_projectized_samples_exist()
