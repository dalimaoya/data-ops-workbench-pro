"""Project form-fill service coverage."""

from __future__ import annotations

import os
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldConfig,
    FormTaskPeriod,
    Notification,
    ProjectFolder,
    ProjectResourceBinding,
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    UserAccount,
    WritebackLog,
    _now_bjt,
)
from app.services.form_fill import (
    FormFillError,
    _task_target_folder_ids,
    copy_form_submission_as_draft,
    create_form_submission,
    create_form_task,
    create_project_form,
    execute_submission_writeback,
    generate_submission_writeback_preview,
    get_form_submission,
    list_form_submissions,
    list_form_tasks,
    list_project_forms,
    get_project_form,
    prepare_submission_writeback_backup,
    review_form_submission,
    scan_form_fill_task_reminders,
    submit_form_submission,
    update_form_submission,
    update_form_task,
    update_form_task_status,
    delete_form_task,
    roll_periods,
)
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import resolve_user_folder_actions, upsert_folder_permission
from app.utils.crypto import encrypt_password
from app.routers.form_fill import SubmissionReviewRequest, api_review_form_submission


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    folder = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="住建局",
        folder_type="fill",
        path="/住建局",
    )
    other_folder = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="城管局",
        folder_type="fill",
        path="/城管局",
    )
    table = TableConfig(
        project_id=project.id,
        table_config_code="TC_FORM_001",
        datasource_id=1,
        db_name="demo",
        table_name="indicator_report",
        table_alias="指标报送",
        primary_key_fields="id",
        status="enabled",
        created_by="admin",
        updated_by="admin",
    )
    db.add_all([folder, other_folder, table])
    db.flush()
    db.add(ProjectResourceBinding(
        project_id=project.id,
        folder_id=folder.id,
        resource_type="table_config",
        resource_id=table.id,
        display_name="指标报送",
        created_by="admin",
        updated_by="admin",
    ))
    db.add_all([
        FieldConfig(
            table_config_id=table.id,
            field_name="id",
            field_alias="主键",
            db_data_type="INTEGER",
            field_order_no=1,
            is_primary_key=1,
            is_editable=0,
            created_by="admin",
            updated_by="admin",
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="report_date",
            field_alias="填报日期",
            db_data_type="DATE",
            field_order_no=2,
            is_required=1,
            created_by="admin",
            updated_by="admin",
        ),
        FieldConfig(
            table_config_id=table.id,
            field_name="amount",
            field_alias="指标数值",
            db_data_type="DECIMAL",
            field_order_no=3,
            created_by="admin",
            updated_by="admin",
        ),
    ])
    db.add_all([
        UserAccount(id=201, username="manager", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=202, username="filler", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=203, username="reviewer", password_hash="x", role="operator", status="enabled"),
        UserAccount(id=204, username="viewer", password_hash="x", role="viewer", status="enabled"),
    ])
    db.flush()
    return project, folder, other_folder, table


def test_form_fill_permission_actions_and_basic_flow():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, other_folder, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            reviewer = db.query(UserAccount).filter(UserAccount.username == "reviewer").one()
            writeback_operator = UserAccount(
                id=206,
                username="writeback_operator",
                password_hash="x",
                role="operator",
                status="enabled",
            )
            db.add(writeback_operator)

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(manager.id),
                actions=["view", "manage_form"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions=["view", "fill", "submit"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(reviewer.id),
                actions=["view", "approve", "writeback"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(writeback_operator.id),
                actions=["writeback"],
                operator="admin",
            )
            db.commit()

            assert {"view", "manage_form"}.issubset(resolve_user_folder_actions(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
            ))

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=None,
                table_config_id=table.id,
                form_name="住建指标填报",
                status="enabled",
            )
            db.commit()
            assert form.folder_id == folder.id
            assert "report_date" in form.form_schema_json
            assert db.query(ProjectResourceBinding).filter(
                ProjectResourceBinding.resource_type == "form",
                ProjectResourceBinding.resource_id == form.id,
                ProjectResourceBinding.folder_id == folder.id,
            ).first() is not None

            assert list_project_forms(db, user=filler, project_id=project.id)["total"] == 1
            writeback_forms = list_project_forms(db, user=writeback_operator, project_id=project.id)
            assert writeback_forms["total"] == 1
            assert writeback_forms["items"][0]["effective_actions"] == ["writeback"]

            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="六月指标报送",
                target_folder_ids=[folder.id],
                status="running",
            )
            db.commit()
            assert list_form_tasks(db, user=filler, project_id=project.id)["total"] == 1
            assert list_form_tasks(db, user=filler, project_id=project.id, folder_id=other_folder.id)["total"] == 0
            writeback_tasks = list_form_tasks(db, user=writeback_operator, project_id=project.id)
            assert writeback_tasks["total"] == 1
            assert writeback_tasks["items"][0]["effective_actions"] == ["writeback"]

            submission = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": 18},
                submit=True,
            )
            db.commit()
            assert submission.status == "submitted"
            assert "schema_preview" in submission.diff_json
            assert list_form_submissions(db, user=filler, project_id=project.id, mine=True)["total"] == 1
            assert list_form_submissions(db, user=reviewer, project_id=project.id)["total"] == 1
            writeback_submission_list = list_form_submissions(db, user=writeback_operator, project_id=project.id)
            assert writeback_submission_list["total"] == 1
            assert writeback_submission_list["items"][0]["effective_actions"] == ["writeback"]
            assert get_form_submission(db, user=writeback_operator, submission_id=submission.id).id == submission.id
            detail = get_form_submission(db, user=reviewer, submission_id=submission.id)
            assert detail.id == submission.id

            returned = review_form_submission(
                db,
                user=reviewer,
                submission_id=submission.id,
                action="return",
                comment="补充来源说明",
            )
            db.commit()
            assert returned.status == "returned"
            assert returned.reviewed_by == "reviewer"

            updated = update_form_submission(
                db,
                user=filler,
                submission_id=submission.id,
                data={"report_date": "2026-06-07", "amount": 20},
            )
            db.commit()
            assert updated.status == "draft"
            assert json.loads(updated.data_json)["amount"] == 20

            resubmitted = submit_form_submission(
                db,
                user=filler,
                submission_id=submission.id,
            )
            db.commit()
            assert resubmitted.status == "submitted"

            reviewed = review_form_submission(
                db,
                user=reviewer,
                submission_id=submission.id,
                action="approve",
                comment="通过",
            )
            db.commit()
            assert reviewed.status == "approved"
            assert reviewed.reviewed_by == "reviewer"

            previewed = generate_submission_writeback_preview(
                db,
                user=writeback_operator,
                submission_id=submission.id,
            )
            db.commit()
            assert "writeback_preflight" in previewed.diff_json
            assert '"will_write": false' in previewed.diff_json
            assert "insert_candidate" in previewed.diff_json
            assert "auto_generated_primary_key_fields" in previewed.diff_json

            copied = copy_form_submission_as_draft(
                db,
                user=filler,
                submission_id=submission.id,
            )
            db.commit()
            assert copied.status == "draft"
            assert copied.submission_code != submission.submission_code
            assert json.loads(copied.data_json)["amount"] == 20
            task_items = list_form_tasks(db, user=filler, project_id=project.id)["items"]
            assert task_items[0]["submission_total"] == 2
            assert task_items[0]["submission_status_counts"]["approved"] == 1
            assert task_items[0]["submission_status_counts"]["draft"] == 1
            assert list_form_submissions(db, user=filler, project_id=project.id, task_id=task.id)["total"] == 2
            assert list_form_submissions(db, user=filler, project_id=project.id, folder_id=folder.id)["total"] == 2
            assert list_form_submissions(db, user=filler, project_id=project.id, folder_id=other_folder.id)["total"] == 0
            assert list_form_submissions(db, user=filler, project_id=project.id, status="draft")["total"] == 1
            assert list_form_submissions(db, user=filler, project_id=project.id, status="approved")["total"] == 1
            assert list_form_submissions(
                db,
                user=filler,
                project_id=project.id,
                statuses=["draft", "approved"],
            )["total"] == 2
            assert list_form_submissions(db, user=filler, project_id=project.id, submitter_user="fill")["total"] == 2
            assert list_form_submissions(db, user=filler, project_id=project.id, submitter_user="reviewer")["total"] == 0
            assert list_form_submissions(db, user=filler, project_id=project.id, mine=True)["total"] == 2
        finally:
            db.close()


def test_prepare_submission_writeback_backup_creates_table_backup():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        business_db = tmp_path / "business.db"
        with sqlite3.connect(business_db) as conn:
            conn.execute("CREATE TABLE indicator_report (id INTEGER PRIMARY KEY AUTOINCREMENT, report_date TEXT, amount REAL)")
            conn.execute("INSERT INTO indicator_report (report_date, amount) VALUES ('2026-06-01', 10)")
            conn.commit()

        db = _session_factory(tmp_path)()
        try:
            project, folder, _, table = _seed(db)
            table.db_name = str(business_db)
            db.add(DatasourceConfig(
                id=1,
                project_id=project.id,
                datasource_code="DS_SQLITE_FORM",
                datasource_name="填报测试库",
                db_type="sqlite",
                host=str(business_db),
                port=0,
                database_name=str(business_db),
                username="",
                password_encrypted=encrypt_password(""),
                status="enabled",
                created_by="admin",
                updated_by="admin",
            ))
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            reviewer = db.query(UserAccount).filter(UserAccount.username == "reviewer").one()
            for user, actions in (
                (manager, ["view", "manage_form"]),
                (filler, ["view", "fill", "submit"]),
                (reviewer, ["view", "approve", "writeback"]),
            ):
                upsert_folder_permission(
                    db,
                    project_id=project.id,
                    folder_id=folder.id,
                    subject_type="user",
                    subject_id=str(user.id),
                    actions=actions,
                    operator="admin",
                )
            db.commit()

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="住建指标填报",
                status="enabled",
            )
            now = _now_bjt()
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="六月指标报送",
                target_folder_ids=[folder.id],
                status="running",
                cycle_type="daily",
                due_at=now - timedelta(days=2) + timedelta(hours=2),
            )
            submission = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": 18},
                submit=True,
            )
            old_time = now - timedelta(days=1)
            submission.created_at = old_time
            submission.updated_at = old_time
            submission.submitted_at = old_time
            reviewed = review_form_submission(
                db,
                user=reviewer,
                submission_id=submission.id,
                action="approve",
            )
            reviewed_diff = json.loads(reviewed.diff_json)
            assert reviewed_diff["period_audit"]["audit_stage"] == "review_approve"
            assert reviewed_diff["period_audit"]["is_backfill"] is True
            assert reviewed_diff["period_audit"]["submission_period_label"] == old_time.strftime("%Y-%m-%d")
            assert "历史周期" in reviewed_diff["period_audit"]["warning"]
            prepared = prepare_submission_writeback_backup(
                db,
                user=reviewer,
                submission_id=submission.id,
            )
            db.commit()

            assert prepared.writeback_batch_no
            assert "backup_version_no" in prepared.diff_json
            prepared_diff = json.loads(prepared.diff_json)
            assert prepared_diff["period_audit"]["audit_stage"] == "writeback_backup"
            assert prepared_diff["writeback_preview"]["period_audit"]["is_backfill"] is True
            backup = db.query(TableBackupVersion).filter(
                TableBackupVersion.related_writeback_batch_no == prepared.writeback_batch_no,
            ).one()
            with sqlite3.connect(business_db) as conn:
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (backup.backup_table_name,),
                ).fetchone()
            assert exists is not None

            executed = execute_submission_writeback(
                db,
                user=reviewer,
                submission_id=submission.id,
            )
            db.commit()
            assert executed.status == "written_back"
            assert executed.writeback_batch_no == prepared.writeback_batch_no
            executed_diff = json.loads(executed.diff_json)
            assert executed_diff["period_audit"]["audit_stage"] == "writeback_execute"
            assert executed_diff["writeback_preview"]["executed"]["period_audit"]["is_backfill"] is True
            writeback_log = db.query(WritebackLog).filter(
                WritebackLog.writeback_batch_no == prepared.writeback_batch_no,
                WritebackLog.backup_version_no == backup.backup_version_no,
            ).first()
            assert writeback_log is not None
            assert "补填周期" in writeback_log.writeback_message
            assert executed.submission_code in writeback_log.writeback_message
            with sqlite3.connect(business_db) as conn:
                count = conn.execute("SELECT COUNT(*) FROM indicator_report").fetchone()[0]
                amount = conn.execute(
                    "SELECT amount FROM indicator_report WHERE report_date='2026-06-07'",
                ).fetchone()[0]
            assert count == 2
            assert amount == 18
        finally:
            db.close()


def test_form_submission_schema_validation_blocks_submit_but_allows_draft():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, _, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(manager.id),
                actions=["view", "manage_form"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions=["view", "fill", "submit"],
                operator="admin",
            )
            db.commit()
            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="住建指标填报",
                status="enabled",
            )
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="六月指标报送",
                target_folder_ids=[folder.id],
                status="running",
            )
            db.commit()

            draft = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"amount": "not-a-number"},
                submit=False,
            )
            db.commit()
            assert draft.status == "draft"
            assert "填报日期为必填项" in draft.validation_result_json
            assert "指标数值必须是数字" in draft.validation_result_json

            try:
                create_form_submission(
                    db,
                    user=filler,
                    task_id=task.id,
                    folder_id=folder.id,
                    data={"amount": "not-a-number"},
                    submit=True,
                )
            except FormFillError as exc:
                assert "填报数据校验未通过" in str(exc)
            else:
                raise AssertionError("invalid submission should not be submitted")
        finally:
            db.close()


def test_daily_form_task_counts_only_current_period_submissions():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, _, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            for user, actions in (
                (manager, ["view", "manage_form"]),
                (filler, ["view", "fill", "submit"]),
            ):
                upsert_folder_permission(
                    db,
                    project_id=project.id,
                    folder_id=folder.id,
                    subject_type="user",
                    subject_id=str(user.id),
                    actions=actions,
                    operator="admin",
                )
            db.commit()

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="每日指标填报",
                status="enabled",
            )
            now = _now_bjt()
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="每日指标报送",
                target_folder_ids=[folder.id],
                status="running",
                cycle_type="daily",
                due_at=now - timedelta(days=2) + timedelta(hours=2),
            )
            old_submission = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-06", "amount": 12},
                submit=True,
            )
            old_time = now - timedelta(days=1)
            old_submission.created_at = old_time
            old_submission.updated_at = old_time
            old_submission.submitted_at = old_time
            db.commit()

            task_item = list_form_tasks(db, user=filler, project_id=project.id)["items"][0]
            assert task_item["current_period_label"] == now.strftime("%Y-%m-%d")
            assert task_item["current_period_state"] in {"open", "overdue"}
            assert task_item["current_period_policy"]
            assert task_item["submission_total"] == 0
            assert task_item["submission_status_counts"] == {}

            reminder = scan_form_fill_task_reminders(db, due_within_hours=4, suppress_within_hours=1)
            assert reminder["matched_task_count"] == 1
            assert reminder["pending_folder_count"] == 1
            assert reminder["notification_count"] == 1
            db.flush()
            notification = db.query(Notification).one()
            assert notification.related_url == f"/form-fill?tab=tasks&task_id={task.id}"

            suppressed = scan_form_fill_task_reminders(db, due_within_hours=4, suppress_within_hours=1)
            assert suppressed["notification_count"] == 0
            assert suppressed["suppressed_notification_count"] == 1

            current_submission = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": 18},
                submit=True,
            )
            db.commit()
            assert current_submission.status == "submitted"

            task_item = list_form_tasks(db, user=filler, project_id=project.id)["items"][0]
            assert task_item["submission_total"] == 1
            assert task_item["submission_status_counts"]["submitted"] == 1
            submissions = {
                item["id"]: item
                for item in list_form_submissions(db, user=filler, project_id=project.id, mine=True)["items"]
            }
            old_item = submissions[old_submission.id]
            current_item = submissions[current_submission.id]
            assert old_item["submission_period_label"] == old_time.strftime("%Y-%m-%d")
            assert old_item["is_current_period_submission"] is False
            assert "历史周期" in old_item["period_review_warning"]
            assert current_item["submission_period_label"] == now.strftime("%Y-%m-%d")
            assert current_item["is_current_period_submission"] is True
            assert current_item["period_review_warning"] is None

            scoped_result = list_form_submissions(db, user=filler, project_id=project.id, mine=True)
            period_summary = scoped_result["period_summary"]
            assert period_summary["total"] == 2
            assert period_summary["current_period_count"] == 1
            assert period_summary["backfill_count"] == 1
            assert period_summary["periods"][0]["total"] >= 1

            backfill_result = list_form_submissions(
                db,
                user=filler,
                project_id=project.id,
                mine=True,
                period_scope="backfill",
            )
            assert backfill_result["total"] == 1
            assert backfill_result["items"][0]["id"] == old_submission.id

            current_result = list_form_submissions(
                db,
                user=filler,
                project_id=project.id,
                mine=True,
                period_scope="current",
            )
            assert current_result["total"] == 1
            assert current_result["items"][0]["id"] == current_submission.id

            old_period_result = list_form_submissions(
                db,
                user=filler,
                project_id=project.id,
                mine=True,
                period_key=old_item["submission_period_key"],
            )
            assert old_period_result["total"] == 1
            assert old_period_result["items"][0]["id"] == old_submission.id

            try:
                list_form_submissions(db, user=filler, project_id=project.id, period_scope="legacy")
            except FormFillError as exc:
                assert "周期筛选不合法" in str(exc)
            else:
                raise AssertionError("invalid period scope should be rejected")

            reminder = scan_form_fill_task_reminders(db, due_within_hours=4, suppress_within_hours=1)
            assert reminder["matched_task_count"] == 0
            assert reminder["pending_folder_count"] == 0
        finally:
            db.close()


def test_form_task_close_and_reopen_blocks_fill_actions():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, _, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            for user, actions in (
                (manager, ["view", "manage_form"]),
                (filler, ["view", "fill", "submit"]),
            ):
                upsert_folder_permission(
                    db,
                    project_id=project.id,
                    folder_id=folder.id,
                    subject_type="user",
                    subject_id=str(user.id),
                    actions=actions,
                    operator="admin",
                )
            db.commit()

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="可关闭任务表单",
                status="enabled",
            )
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="可关闭任务",
                target_folder_ids=[folder.id],
                status="running",
            )
            draft = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": 1},
                submit=False,
            )
            db.commit()

            try:
                update_form_task_status(db, user=filler, task_id=task.id, status="closed")
            except FormFillError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("filler should not close task")

            closed = update_form_task_status(db, user=manager, task_id=task.id, status="closed")
            db.commit()
            assert closed.status == "closed"
            task_item = list_form_tasks(db, user=manager, project_id=project.id)["items"][0]
            assert task_item["current_period_state"] == "closed"

            for action in (
                lambda: create_form_submission(
                    db,
                    user=filler,
                    task_id=task.id,
                    folder_id=folder.id,
                    data={"report_date": "2026-06-08", "amount": 2},
                    submit=False,
                ),
                lambda: update_form_submission(
                    db,
                    user=filler,
                    submission_id=draft.id,
                    data={"report_date": "2026-06-07", "amount": 3},
                ),
                lambda: submit_form_submission(db, user=filler, submission_id=draft.id),
            ):
                try:
                    action()
                except FormFillError as exc:
                    assert "填报任务已关闭" in str(exc)
                else:
                    raise AssertionError("closed task should block fill action")
                db.rollback()

            reopened = update_form_task_status(db, user=manager, task_id=task.id, status="running")
            db.commit()
            assert reopened.status == "running"
            update_form_submission(
                db,
                user=filler,
                submission_id=draft.id,
                data={"report_date": "2026-06-07", "amount": 4},
            )
            submitted = submit_form_submission(db, user=filler, submission_id=draft.id)
            db.commit()
            assert submitted.status == "submitted"
        finally:
            db.close()


def test_update_and_delete_form_task():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, other_folder, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            for fid in (folder.id, other_folder.id):
                upsert_folder_permission(db, project_id=project.id, folder_id=fid, subject_type="user",
                                         subject_id=str(manager.id), actions=["view", "manage_form"], operator="admin")
            upsert_folder_permission(db, project_id=project.id, folder_id=folder.id, subject_type="user",
                                     subject_id=str(filler.id), actions=["view", "fill"], operator="admin")
            db.commit()
            form = create_project_form(db, user=manager, project_id=project.id, folder_id=folder.id,
                                       table_config_id=table.id, form_name="可编辑任务表单", status="enabled")
            task = create_form_task(db, user=manager, form_id=form.id, task_name="原名",
                                    target_folder_ids=[folder.id], cycle_type="once", status="running")
            db.commit()

            # 编辑:改名 / 加部门 / 改周期 / 改截止 / 改策略
            due = _now_bjt()
            updated = update_form_task(db, user=manager, task_id=task.id, task_name="改后名",
                                       target_folder_ids=[folder.id, other_folder.id], cycle_type="monthly",
                                       due_at=due, submit_policy="per_task", remark="备注")
            db.commit()
            assert updated.task_name == "改后名" and updated.cycle_type == "monthly" and updated.submit_policy == "per_task"
            assert set(_task_target_folder_ids(updated)) == {folder.id, other_folder.id}

            # 无 manage_form 的人不能编辑
            try:
                update_form_task(db, user=filler, task_id=task.id, task_name="x", target_folder_ids=[folder.id])
            except FormFillError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("filler should not edit task")
            db.rollback()

            # 目标部门不能为空
            try:
                update_form_task(db, user=manager, task_id=task.id, task_name="改后名", target_folder_ids=[])
            except FormFillError as exc:
                assert "目标文件夹" in str(exc) or exc.status_code == 400
            else:
                raise AssertionError("empty target should be rejected")
            db.rollback()

            # 删除:软删,列表不再可见;重复删除 404
            delete_form_task(db, user=manager, task_id=task.id)
            db.commit()
            assert list_form_tasks(db, user=manager, project_id=project.id)["total"] == 0
            try:
                delete_form_task(db, user=manager, task_id=task.id)
            except FormFillError as exc:
                assert exc.status_code == 404
            else:
                raise AssertionError("deleting twice should 404")
        finally:
            db.close()


def test_recurring_task_activates_periods_and_rolls():
    """周期任务(monthly)自动开启持久化周期:create→auto_period=1、开当期、冻结分母;
    一次性任务保持 legacy(auto_period=0)。窗口过期后 roll_periods 关旧开新。"""
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, other_folder, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            for fid in (folder.id, other_folder.id):
                upsert_folder_permission(db, project_id=project.id, folder_id=fid, subject_type="user",
                                         subject_id=str(manager.id), actions=["view", "manage_form", "fill", "submit"], operator="admin")
            db.commit()
            form = create_project_form(db, user=manager, project_id=project.id, folder_id=folder.id,
                                       table_config_id=table.id, form_name="月报表单", status="enabled")

            # 一次性任务 = legacy(不开周期)
            once = create_form_task(db, user=manager, form_id=form.id, task_name="一次性任务",
                                    target_folder_ids=[folder.id], cycle_type="once", status="running")
            assert once.auto_period == 0
            assert db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == once.id).count() == 0

            # 月报任务 = 自动开期 + 冻结分母(两个部门 manager 都能 fill)
            task = create_form_task(db, user=manager, form_id=form.id, task_name="月报",
                                    target_folder_ids=[folder.id, other_folder.id], cycle_type="monthly",
                                    due_at=datetime(2026, 6, 30, 18, 0), status="running")
            db.commit()
            assert task.auto_period == 1
            periods = db.query(FormTaskPeriod).filter(FormTaskPeriod.task_id == task.id, FormTaskPeriod.is_deleted == 0).all()
            assert len(periods) == 1 and periods[0].period_type == "monthly" and periods[0].target_total == 2
            jun_code = periods[0].period_code

            # 滚到下月:关 6 月、开 7 月(新 code、新冻结快照)
            roll_periods(db, task, operator="auto", now=datetime(2026, 7, 1, 9, 0))
            db.commit()
            by_code = {p.period_code: p.status for p in db.query(FormTaskPeriod).filter(
                FormTaskPeriod.task_id == task.id, FormTaskPeriod.is_deleted == 0).all()}
            assert by_code.get(jun_code) == "closed"
            assert len(by_code) == 2 and any(c != jun_code for c in by_code)
        finally:
            db.close()


def test_multi_folder_task_keeps_submitters_and_reviewers_in_their_folder_scope():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, other_folder, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler_a = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            reviewer_a = db.query(UserAccount).filter(UserAccount.username == "reviewer").one()
            filler_b = UserAccount(id=205, username="filler_b", password_hash="x", role="operator", status="enabled")
            reviewer_b = UserAccount(id=206, username="reviewer_b", password_hash="x", role="operator", status="enabled")
            db.add_all([filler_b, reviewer_b])
            db.flush()

            for scoped_folder in (folder, other_folder):
                upsert_folder_permission(
                    db,
                    project_id=project.id,
                    folder_id=scoped_folder.id,
                    subject_type="user",
                    subject_id=str(manager.id),
                    actions=["view", "manage_form"],
                    operator="admin",
                )
            for scoped_user, scoped_folder, actions in (
                (filler_a, folder, ["view", "fill", "submit"]),
                (filler_b, other_folder, ["view", "fill", "submit"]),
                (reviewer_a, folder, ["view", "approve"]),
                (reviewer_b, other_folder, ["view", "approve"]),
            ):
                upsert_folder_permission(
                    db,
                    project_id=project.id,
                    folder_id=scoped_folder.id,
                    subject_type="user",
                    subject_id=str(scoped_user.id),
                    actions=actions,
                    operator="admin",
                )
            db.commit()

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="跨目录指标填报",
                status="enabled",
            )
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="跨目录六月指标报送",
                target_folder_ids=[folder.id, other_folder.id],
                status="running",
            )
            db.commit()

            assert list_form_tasks(db, user=filler_a, project_id=project.id, folder_id=folder.id)["total"] == 1
            assert list_form_tasks(db, user=filler_b, project_id=project.id, folder_id=other_folder.id)["total"] == 1
            assert get_project_form(db, user=filler_b, form_id=form.id).id == form.id

            submission_a = create_form_submission(
                db,
                user=filler_a,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": 11},
                submit=True,
            )
            submission_b = create_form_submission(
                db,
                user=filler_b,
                task_id=task.id,
                folder_id=other_folder.id,
                data={"report_date": "2026-06-07", "amount": 22},
                submit=True,
            )
            db.commit()

            assert list_form_submissions(db, user=filler_a, project_id=project.id)["total"] == 1
            assert list_form_submissions(db, user=filler_b, project_id=project.id)["total"] == 1
            assert list_form_submissions(db, user=filler_a, project_id=project.id, mine=True)["items"][0]["id"] == submission_a.id
            assert list_form_submissions(db, user=filler_b, project_id=project.id, mine=True)["items"][0]["id"] == submission_b.id
            assert list_form_submissions(db, user=reviewer_a, project_id=project.id)["items"][0]["id"] == submission_a.id
            assert list_form_submissions(db, user=reviewer_b, project_id=project.id)["items"][0]["id"] == submission_b.id

            assert list_form_tasks(db, user=filler_a, project_id=project.id)["items"][0]["submission_total"] == 1
            assert list_form_tasks(db, user=filler_b, project_id=project.id)["items"][0]["submission_total"] == 1
            assert list_form_tasks(db, user=manager, project_id=project.id)["items"][0]["submission_total"] == 2

            try:
                get_form_submission(db, user=reviewer_a, submission_id=submission_b.id)
            except FormFillError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("reviewer_a should not see other folder submission")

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
                raise AssertionError("reviewer_a should not approve other folder submission")
        finally:
            db.close()


def test_viewer_role_cannot_gain_manage_form_or_submit_even_if_granted():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, _, table = _seed(db)
            viewer = db.query(UserAccount).filter(UserAccount.username == "viewer").one()
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(viewer.id),
                actions=["view", "manage_form", "submit"],
                operator="admin",
            )
            db.commit()

            assert resolve_user_folder_actions(
                db,
                user=viewer,
                project_id=project.id,
                folder_id=folder.id,
            ) == {"view"}

            try:
                create_project_form(
                    db,
                    user=viewer,
                    project_id=project.id,
                    folder_id=folder.id,
                    table_config_id=table.id,
                    form_name="无权表单",
                )
            except FormFillError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("viewer should not create form")
        finally:
            db.close()


def test_form_fill_high_risk_failure_is_audited():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, folder, _, table = _seed(db)
            manager = db.query(UserAccount).filter(UserAccount.username == "manager").one()
            filler = db.query(UserAccount).filter(UserAccount.username == "filler").one()
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(manager.id),
                actions=["view", "manage_form"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder.id,
                subject_type="user",
                subject_id=str(filler.id),
                actions=["view", "fill", "submit"],
                operator="admin",
            )
            db.commit()

            form = create_project_form(
                db,
                user=manager,
                project_id=project.id,
                folder_id=folder.id,
                table_config_id=table.id,
                form_name="失败审计表单",
                status="enabled",
            )
            task = create_form_task(
                db,
                user=manager,
                form_id=form.id,
                task_name="失败审计任务",
                target_folder_ids=[folder.id],
                status="running",
            )
            submission = create_form_submission(
                db,
                user=filler,
                task_id=task.id,
                folder_id=folder.id,
                data={"report_date": "2026-06-07", "amount": "12"},
                submit=True,
            )
            db.commit()

            try:
                api_review_form_submission(
                    submission.id,
                    SubmissionReviewRequest(action="approve"),
                    db=db,
                    user=filler,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("filler should not approve without approve permission")

            failure_log = db.query(SystemOperationLog).filter(
                SystemOperationLog.operation_module == "填报管理",
                SystemOperationLog.operation_type == "审核通过",
                SystemOperationLog.operation_status == "failed",
                SystemOperationLog.target_id == submission.id,
            ).one()
            assert failure_log.project_id == project.id
            assert failure_log.target_code == submission.submission_code
            assert failure_log.operator_user == filler.username
            assert "无权操作该项目文件夹范围" in failure_log.operation_message
        finally:
            db.close()


if __name__ == "__main__":
    test_form_fill_permission_actions_and_basic_flow()
    test_prepare_submission_writeback_backup_creates_table_backup()
    test_form_submission_schema_validation_blocks_submit_but_allows_draft()
    test_daily_form_task_counts_only_current_period_submissions()
    test_form_task_close_and_reopen_blocks_fill_actions()
    test_multi_folder_task_keeps_submitters_and_reviewers_in_their_folder_scope()
    test_viewer_role_cannot_gain_manage_form_or_submit_even_if_granted()
    test_form_fill_high_risk_failure_is_audited()
