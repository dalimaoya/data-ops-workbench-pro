"""Read-only readiness tool coverage."""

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
from tools.project_deliverable_readiness import (
    analyze_database,
    build_sample_plan,
    render_markdown,
    render_sample_plan_markdown,
)


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _run_readiness_cli(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    tool_path = Path(__file__).resolve().parents[1] / "tools" / "project_deliverable_readiness.py"
    return subprocess.run(
        [sys.executable, str(tool_path), "--db", str(db_path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_readiness_report_flags_real_sample_gaps_without_writing():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            project = ProjectSpace(
                project_code="DEFAULT",
                project_name="默认项目",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            db.add(ProjectFolder(
                project_id=project.id,
                folder_name="默认目录",
                folder_type="data",
                path="/",
            ))
            db.add(UserAccount(
                username="admin",
                password_hash="redacted",
                role="superadmin",
                status="enabled",
            ))
            db.commit()

            report = analyze_database(tmp_path / "platform.db")
            assert report["delivery_ready"] is False
            assert {"non_superadmin_users", "folder_permissions", "project_memory"}.issubset(
                set(report["confirm_required_gaps"])
            )
            checks = {item["key"]: item for item in report["checks"]}
            assert checks["project_space"]["status"] == "pass"
            assert checks["multi_folder"]["status"] == "gap"
            assert checks["folder_permissions"]["confirm_required"] is True
            assert "password_hash" not in render_markdown(report)

            plan = build_sample_plan(report)
            assert plan["plan_status"] == "confirmation_required"
            assert plan["writes_database"] is False
            assert plan["preflight"]["status"] == "clear"
            assert {item["key"] for item in plan["folders"]} == {"folder_housing", "folder_city_admin"}
            assert any(item["target"] == "codex_no_scope / operator" for item in plan["users"])
            assert any(item["action"] == "leave_without_grants" for item in plan["permissions"])
            assert any(item["action"] == "create_manual_project_memory" for item in plan["project_memory"])
            assert "是否允许" in plan["confirmation_questions"][0]
            package = plan["confirmation_package"]
            assert package["status"] == "blocked_until_user_confirmation"
            assert package["requires_user_confirmation"] is True
            assert any(item["phase"] == "backup_before_changes" for item in package["execution_order"])
            assert any("codex_no_scope" in item for item in package["acceptance_checks"])
            assert package["rollback_order"][0]["phase"] == "project_memory"
            plan_markdown = render_sample_plan_markdown(plan)
            assert "Writes database: `False`" in plan_markdown
            assert "## Preflight" in plan_markdown
            assert "## Confirmation Package" in plan_markdown
            assert "blocked_until_user_confirmation" in plan_markdown
            assert "codex_no_scope" in plan_markdown
            assert "password_hash" not in plan_markdown
        finally:
            db.close()


def test_plan_only_json_outputs_only_plan_and_conflict_gate_is_separate_from_gaps():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "platform.db"
        db = _session_factory(tmp_path)()
        try:
            project = ProjectSpace(
                project_code="DEFAULT",
                project_name="默认项目",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            db.add(ProjectFolder(
                project_id=project.id,
                folder_name="默认目录",
                folder_type="data",
                path="/",
            ))
            db.add(UserAccount(
                username="admin",
                password_hash="redacted",
                role="superadmin",
                status="enabled",
            ))
            db.commit()

            result = _run_readiness_cli(db_path, "--plan-only", "--format", "json")
            assert result.returncode == 0
            plan = json.loads(result.stdout)
            assert plan["plan_status"] == "confirmation_required"
            assert plan["preflight"]["status"] == "clear"
            assert plan["confirmation_package"]["status"] == "blocked_until_user_confirmation"
            assert "db_path" not in plan
            assert "sample_plan" not in plan

            gate_result = _run_readiness_cli(db_path, "--plan-only", "--fail-on-plan-conflict")
            assert gate_result.returncode == 0

            gap_result = _run_readiness_cli(db_path, "--plan-only", "--fail-on-gap")
            assert gap_result.returncode == 1
        finally:
            db.close()


def test_readiness_plan_preflight_reports_existing_sample_conflicts():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            project = ProjectSpace(
                project_code="DEFAULT",
                project_name="默认项目",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            db.add_all([
                ProjectFolder(
                    project_id=project.id,
                    folder_name="默认目录",
                    folder_type="data",
                    path="/",
                ),
                ProjectFolder(
                    project_id=project.id,
                    folder_name="住建局",
                    folder_type="fill",
                    path="/住建局",
                ),
                UserAccount(
                    username="admin",
                    password_hash="redacted",
                    role="superadmin",
                    status="enabled",
                ),
                UserAccount(
                    username="codex_no_scope",
                    password_hash="redacted",
                    role="operator",
                    status="disabled",
                ),
                ProjectMemoryEntry(
                    project_id=project.id,
                    folder_id=None,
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

            report = analyze_database(tmp_path / "platform.db")
            plan = build_sample_plan(report)
            assert plan["plan_status"] == "confirmation_required"
            preflight = plan["preflight"]
            assert preflight["status"] == "conflict"
            by_key = {item["key"]: item for item in preflight["checks"]}
            assert by_key["folder_path_conflicts"]["conflicts"] == ["/住建局"]
            assert by_key["username_conflicts"]["conflicts"] == ["codex_no_scope"]
            assert by_key["project_memory_conflicts"]["conflicts"] == ["field_alias:dept_code"]
            markdown = render_sample_plan_markdown(plan)
            assert "| folder_path_conflicts | conflict |" in markdown

            result = _run_readiness_cli(tmp_path / "platform.db", "--plan-only", "--fail-on-plan-conflict")
            assert result.returncode == 1
        finally:
            db.close()


def test_readiness_report_passes_with_projectized_acceptance_samples():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            project = ProjectSpace(
                project_code="ACCEPTANCE",
                project_name="验收项目",
                project_type="operations",
                status="enabled",
            )
            db.add(project)
            db.flush()
            root = ProjectFolder(project_id=project.id, folder_name="根目录", folder_type="data", path="/")
            folder_a = ProjectFolder(
                project_id=project.id,
                parent_id=None,
                folder_name="住建局",
                folder_type="fill",
                path="/住建局",
            )
            folder_b = ProjectFolder(
                project_id=project.id,
                parent_id=None,
                folder_name="城管局",
                folder_type="fill",
                path="/城管局",
            )
            db.add_all([root, folder_a, folder_b])
            db.flush()
            folder_a.parent_id = root.id
            folder_b.parent_id = root.id

            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            filler = UserAccount(username="filler", password_hash="x", role="operator", status="enabled")
            db.add_all([admin, filler])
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
                datasource_code="DS_ACCEPTANCE",
                datasource_name="验收数据源",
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
                table_config_code="TC_ACCEPTANCE",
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
                form_code="FORM_ACCEPTANCE",
                form_name="验收表单",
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
                task_code="FFT_ACCEPTANCE",
                task_name="验收填报任务",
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
                submission_code="SUB_ACCEPTANCE",
                submitter_user="filler",
                status="submitted",
                data_json="{}",
            ))

            db.add(TableBackupVersion(
                project_id=project.id,
                backup_version_no="TB_ACCEPTANCE",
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
                task_id="EXP_ACCEPTANCE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                export_type="all",
                status="completed",
                operator_user="admin",
            ))
            db.add(ImportTaskLog(
                project_id=project.id,
                import_batch_no="IMP_ACCEPTANCE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                import_file_name="acceptance.xlsx",
                validation_status="passed",
                import_status="ready",
                operator_user="admin",
            ))
            db.add(WritebackLog(
                project_id=project.id,
                writeback_batch_no="WB_ACCEPTANCE",
                table_config_id=table.id,
                datasource_id=datasource.id,
                total_row_count=1,
                writeback_status="success",
                operator_user="admin",
            ))
            db.commit()

            report = analyze_database(tmp_path / "platform.db")
            assert report["delivery_ready"] is True
            assert report["confirm_required_gaps"] == []
            assert all(item["status"] == "pass" for item in report["checks"])
            markdown = render_markdown(report)
            assert "Overall: **READY**" in markdown
            assert "redacted" not in markdown
            plan = build_sample_plan(report)
            assert plan["plan_status"] == "not_needed"
            assert plan["preflight"]["status"] == "clear"
            assert plan["confirmation_package"]["status"] == "not_required"
            assert plan["confirmation_package"]["requires_user_confirmation"] is False
            assert plan["folders"] == []
            assert plan["confirmation_questions"] == []
        finally:
            db.close()


if __name__ == "__main__":
    test_readiness_report_flags_real_sample_gaps_without_writing()
    test_plan_only_json_outputs_only_plan_and_conflict_gate_is_separate_from_gaps()
    test_readiness_plan_preflight_reports_existing_sample_conflicts()
    test_readiness_report_passes_with_projectized_acceptance_samples()
