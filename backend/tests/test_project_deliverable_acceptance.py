"""Projectized deliverable acceptance coverage on a temporary database."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.ai.smart_import_engine import map_fields
from app.database import Base
from app.models import (
    FieldConfig,
    ProjectFolder,
    ProjectMemoryEntry,
    ProjectResourceBinding,
    TableConfig,
    UserAccount,
)
from app.services.form_fill import (
    FormFillError,
    create_form_submission,
    create_form_task,
    create_project_form,
    get_form_submission,
    list_form_submissions,
    list_form_tasks,
    list_project_forms,
    review_form_submission,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_memory import (
    build_project_memory_context,
    create_project_memory_entry,
    upsert_project_memory_entry,
)
from app.services.project_permissions import upsert_folder_permission


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'platform.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_acceptance_scope(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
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
    table = TableConfig(
        project_id=project.id,
        table_config_code="TC_DELIVERABLE_ACCEPT",
        datasource_id=1,
        db_name="demo",
        table_name="indicator_report",
        table_alias="指标填报",
        primary_key_fields="id",
        status="enabled",
        created_by="admin",
        updated_by="admin",
    )
    db.add_all([folder_a, folder_b, table])
    db.flush()
    db.add(
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=folder_a.id,
            resource_type="table_config",
            resource_id=table.id,
            display_name="指标填报",
            created_by="admin",
            updated_by="admin",
        )
    )
    db.add_all(
        [
            FieldConfig(
                table_config_id=table.id,
                field_name="id",
                field_alias="主键",
                db_data_type="INTEGER",
                field_order_no=1,
                is_primary_key=1,
                include_in_import=0,
                is_editable=0,
                created_by="admin",
                updated_by="admin",
            ),
            FieldConfig(
                table_config_id=table.id,
                field_name="dept_code",
                field_alias="组织编码",
                db_data_type="TEXT",
                field_order_no=2,
                is_required=1,
                include_in_import=1,
                created_by="admin",
                updated_by="admin",
            ),
            FieldConfig(
                table_config_id=table.id,
                field_name="amount",
                field_alias="指标数值",
                db_data_type="DECIMAL",
                field_order_no=3,
                include_in_import=1,
                created_by="admin",
                updated_by="admin",
            ),
        ]
    )
    users = [
        UserAccount(id=501, username="form_manager", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=502, username="filler_a", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=503, username="filler_b", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=504, username="reviewer_a", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=505, username="reviewer_b", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=506, username="writeback_a", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=507, username="memory_ops", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=508, username="no_scope", password_hash="x", role="operator", status="enabled"),
    ]
    db.add_all(users)
    db.flush()
    by_name = {user.username: user for user in users}
    return project, folder_a, folder_b, table, by_name


def _grant(db, project_id: int, folder_id: int, user_id: int, actions: list[str]) -> None:
    upsert_folder_permission(
        db,
        project_id=project_id,
        folder_id=folder_id,
        subject_type="user",
        subject_id=str(user_id),
        actions=actions,
        operator="admin",
    )


def test_projectized_acceptance_uses_temp_db_for_permissions_and_memory():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder_a, folder_b, table, users = _seed_acceptance_scope(db)
            manager = users["form_manager"]
            filler_a = users["filler_a"]
            filler_b = users["filler_b"]
            reviewer_a = users["reviewer_a"]
            reviewer_b = users["reviewer_b"]
            writeback_a = users["writeback_a"]
            memory_ops = users["memory_ops"]
            no_scope = users["no_scope"]

            for folder in (folder_a, folder_b):
                _grant(db, project.id, folder.id, manager.id, ["view", "manage_form"])
            _grant(db, project.id, folder_a.id, filler_a.id, ["view", "fill", "submit"])
            _grant(db, project.id, folder_b.id, filler_b.id, ["view", "fill", "submit"])
            _grant(db, project.id, folder_a.id, reviewer_a.id, ["view", "approve"])
            _grant(db, project.id, folder_b.id, reviewer_b.id, ["view", "approve"])
            _grant(db, project.id, folder_a.id, writeback_a.id, ["writeback"])
            _grant(db, project.id, folder_a.id, memory_ops.id, ["manage_memory"])

            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=None,
                memory_type="business_term",
                key="接待口径",
                value="演示接待数据以项目目录为准",
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            manual_memory = create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                memory_type="field_alias",
                key="dept_code",
                value="十三师部门编码",
                aliases=["部门代码"],
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            create_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder_b.id,
                memory_type="field_alias",
                key="dept_code_b",
                value="城管部门编码",
                source_type="manual",
                confidence=1,
                status="confirmed",
                operator="admin",
            )
            db.commit()

            kept, created, action = upsert_project_memory_entry(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                memory_type="field_alias",
                key="dept_code",
                value="AI部门编码",
                source_type="accepted_ai",
                confidence=0.92,
                status="confirmed",
                operator="filler_a",
            )
            db.commit()
            assert created is False
            assert action == "kept_manual"
            assert kept.id == manual_memory.id
            assert kept.memory_value == "十三师部门编码"

            memory_context = build_project_memory_context(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                memory_types=["business_term", "field_alias"],
                limit=20,
                user=memory_ops,
            )
            assert {item["key"] for item in memory_context["items"]} == {"接待口径", "dept_code"}
            assert "城管部门编码" not in memory_context["context_text"]

            mappings = map_fields(
                ["部门代码", "指标数值"],
                table.id,
                db,
                use_ai=False,
                project_id=project.id,
                folder_id=folder_a.id,
            )
            by_source = {item["source_column"]: item for item in mappings}
            assert by_source["部门代码"]["target_field"] == "dept_code"
            assert by_source["部门代码"]["match_type"] == "project_memory"

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder_a.id,
                table_config_id=table.id,
                form_name="跨目录项目填报",
                status="enabled",
            )
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="项目验收填报任务",
                target_folder_ids=[folder_a.id, folder_b.id],
                status="running",
            )
            submission_a = create_form_submission(
                db,
                user=filler_a,
                task_id=task.id,
                folder_id=folder_a.id,
                data={"dept_code": "A001", "amount": 12},
                submit=True,
            )
            submission_b = create_form_submission(
                db,
                user=filler_b,
                task_id=task.id,
                folder_id=folder_b.id,
                data={"dept_code": "B001", "amount": 22},
                submit=True,
            )
            db.commit()

            assert list_project_forms(db, user=filler_a, project_id=project.id)["total"] == 1
            assert list_form_tasks(db, user=filler_a, project_id=project.id)["total"] == 1
            assert list_form_tasks(db, user=no_scope, project_id=project.id)["total"] == 0
            assert list_form_submissions(db, user=no_scope, project_id=project.id)["total"] == 0
            assert list_form_submissions(db, user=filler_a, project_id=project.id)["items"][0]["id"] == submission_a.id
            assert list_form_submissions(db, user=filler_b, project_id=project.id)["items"][0]["id"] == submission_b.id
            assert list_form_submissions(db, user=reviewer_a, project_id=project.id)["items"][0]["id"] == submission_a.id
            assert list_form_submissions(db, user=reviewer_b, project_id=project.id)["items"][0]["id"] == submission_b.id

            writeback_items = list_form_submissions(db, user=writeback_a, project_id=project.id)["items"]
            assert [item["id"] for item in writeback_items] == [submission_a.id]
            assert writeback_items[0]["effective_actions"] == ["writeback"]
            assert get_form_submission(db, user=writeback_a, submission_id=submission_a.id).id == submission_a.id

            approved = review_form_submission(
                db,
                user=reviewer_a,
                submission_id=submission_a.id,
                action="approve",
                comment="通过验收",
            )
            db.commit()
            assert approved.status == "approved"

            try:
                review_form_submission(
                    db,
                    user=reviewer_a,
                    submission_id=submission_b.id,
                    action="approve",
                )
            except FormFillError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("reviewer_a should not approve folder_b submission")

            assert db.query(ProjectMemoryEntry).filter(
                ProjectMemoryEntry.project_id == project.id,
                ProjectMemoryEntry.memory_type == "field_alias",
                ProjectMemoryEntry.is_deleted == 0,
            ).count() == 2
        finally:
            db.close()


if __name__ == "__main__":
    test_projectized_acceptance_uses_temp_db_for_permissions_and_memory()
