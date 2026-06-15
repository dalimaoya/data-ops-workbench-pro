"""Data maintenance read-side project folder permission coverage."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    ApprovalRequest,
    DatasourceConfig,
    ExportTask,
    FieldConfig,
    ImportTaskLog,
    ProjectFolder,
    ProjectResourceBinding,
    TableConfig,
    UserAccount,
    UserDatasourcePermission,
)
from app.routers import field_config as field_config_router
from app.routers.approvals import (
    ApprovalCreateRequest,
    ApprovalRejectRequest,
    create_approval,
    get_approval_detail,
    list_approvals,
    reject_request,
)
from app.routers.ai_batch_fill import _get_table_and_ds as _get_batch_fill_table_and_ds
from app.routers.ai_smart_fill import _get_table_and_ds as _get_smart_fill_table_and_ds
from app.routers.writeback_multi import _writeback_single_table
from app.schemas.table_config import FieldConfigBatchUpdate, FieldConfigUpdate, TableConfigUpdate
from app.services.approval_execution import ApprovalExecutionError, execute_approved_operation
from app.services.maintenance_catalog import list_maintenance_table_catalog
from app.services.maintenance_export_actions import (
    MaintenanceExportActionError,
    execute_template_export_action,
    get_export_task_download_action,
    list_export_tasks_action,
)
from app.services.maintenance_import_tasks import (
    MaintenanceImportTaskError,
    execute_import_task_writeback,
    get_import_task_detail,
)
from app.services.maintenance_import_upload import MaintenanceImportUploadError, import_template_upload_action
from app.services.maintenance_lookup import MaintenanceLookupError, get_table_config
from app.services.maintenance_online_actions import MaintenanceOnlineActionError, execute_inline_update_action
from app.services.maintenance_read_actions import MaintenanceReadActionError, get_max_primary_key_action
from app.services.project_context import ensure_default_project, ensure_project_root_folder
from app.services.project_permissions import upsert_folder_permission
from app.services.table_config_actions import delete_managed_table, update_managed_table
from app.services.table_config_listing import count_managed_tables, list_managed_tables
from app.utils.crypto import encrypt_password


def _session_factory(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_catalog(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    folder_a = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="住建局",
        folder_type="data",
        path="/住建局",
    )
    folder_b = ProjectFolder(
        project_id=project.id,
        parent_id=root.id,
        folder_name="城管局",
        folder_type="data",
        path="/城管局",
    )
    db.add_all([folder_a, folder_b])
    db.flush()

    user = UserAccount(id=201, username="ops_perm", password_hash="x", role="operator", status="enabled")
    db.add(user)
    datasource = DatasourceConfig(
        project_id=project.id,
        datasource_code="PERM_SQLITE",
        datasource_name="Permission SQLite",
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
    db.add(UserDatasourcePermission(user_id=user.id, datasource_id=datasource.id))

    table_a = TableConfig(
        project_id=project.id,
        table_config_code="TC_PERM_A",
        datasource_id=datasource.id,
        table_name="table_a",
        table_alias="住建指标",
        primary_key_fields="id",
        status="enabled",
    )
    table_b = TableConfig(
        project_id=project.id,
        table_config_code="TC_PERM_B",
        datasource_id=datasource.id,
        table_name="table_b",
        table_alias="城管指标",
        primary_key_fields="id",
        status="enabled",
    )
    legacy_table = TableConfig(
        project_id=project.id,
        table_config_code="TC_PERM_LEGACY",
        datasource_id=datasource.id,
        table_name="legacy_table",
        table_alias="历史指标",
        primary_key_fields="id",
        status="enabled",
    )
    db.add_all([table_a, table_b, legacy_table])
    db.flush()

    db.add_all([
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=folder_a.id,
            resource_type="table_config",
            resource_id=table_a.id,
            display_name=table_a.table_alias,
        ),
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=folder_b.id,
            resource_type="table_config",
            resource_id=table_b.id,
            display_name=table_b.table_alias,
        ),
        ProjectResourceBinding(
            project_id=project.id,
            folder_id=None,
            resource_type="table_config",
            resource_id=legacy_table.id,
            display_name=legacy_table.table_alias,
        ),
    ])
    db.commit()
    return project, root, folder_a, folder_b, user, table_a, table_b, legacy_table


def test_data_maintenance_catalog_only_lists_authorized_folder_tables():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, _, folder_a, _, user, table_a, table_b, legacy_table = _seed_catalog(db)
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            result = list_maintenance_table_catalog(
                db,
                user=user,
                keyword=None,
                project_id=project.id,
                datasource_id=None,
                db_name=None,
                page=1,
                page_size=20,
            )

            visible_ids = {item["id"] for item in result.items}
            assert visible_ids == {table_a.id}
            assert table_b.id not in visible_ids
            assert legacy_table.id not in visible_ids

            managed_rows = list_managed_tables(
                db,
                user,
                project_id=None,
                datasource_id=None,
                db_name=None,
                status=None,
                keyword=None,
                page=1,
                page_size=20,
            )
            assert {item.id for item in managed_rows} == {table_a.id}
            assert count_managed_tables(
                db,
                user,
                project_id=None,
                datasource_id=None,
                db_name=None,
                status=None,
                keyword=None,
            )["total"] == 1

            try:
                get_max_primary_key_action(db, table_config_id=table_b.id, user=user)
            except MaintenanceReadActionError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("unauthorized table should be blocked before remote read")
        finally:
            db.close()


def test_root_folder_grant_can_read_unfoldered_legacy_tables():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, root, _, _, user, _, _, legacy_table = _seed_catalog(db)
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=root.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            result = list_maintenance_table_catalog(
                db,
                user=user,
                keyword=None,
                project_id=project.id,
                datasource_id=None,
                db_name=None,
                page=1,
                page_size=20,
            )

            visible_ids = {item["id"] for item in result.items}
            assert legacy_table.id in visible_ids
        finally:
            db.close()


def test_table_and_field_config_write_actions_require_folder_edit_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, _, folder_a, _, user, table_a, table_b, _ = _seed_catalog(db)
            field_a = FieldConfig(
                table_config_id=table_a.id,
                field_name="name",
                field_alias="名称",
                db_data_type="TEXT",
                field_order_no=1,
            )
            field_b = FieldConfig(
                table_config_id=table_b.id,
                field_name="name",
                field_alias="名称",
                db_data_type="TEXT",
                field_order_no=1,
            )
            db.add_all([field_a, field_b])
            db.flush()

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            try:
                update_managed_table(
                    table_a.id,
                    TableConfigUpdate(table_alias="不应更新"),
                    db,
                    user,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not update table config")

            try:
                field_config_router.update_field(
                    field_a.id,
                    FieldConfigUpdate(field_alias="不应更新"),
                    db=db,
                    user=user,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not update field config")

            try:
                field_config_router.batch_update_fields(
                    FieldConfigBatchUpdate(
                        field_ids=[99999, field_a.id],
                        updates=FieldConfigUpdate(include_in_export=0),
                    ),
                    db=db,
                    user=user,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not batch update field config")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view", "edit"],
                operator="admin",
            )
            db.commit()

            updated_table = update_managed_table(
                table_a.id,
                TableConfigUpdate(table_alias="住建指标新版"),
                db,
                user,
            )
            assert updated_table.table_alias == "住建指标新版"

            updated_field = field_config_router.update_field(
                field_a.id,
                FieldConfigUpdate(field_alias="指标名称"),
                db=db,
                user=user,
            )
            assert updated_field.field_alias == "指标名称"

            result = field_config_router.batch_update_fields(
                FieldConfigBatchUpdate(
                    field_ids=[99999, field_a.id],
                    updates=FieldConfigUpdate(include_in_export=0),
                ),
                db=db,
                user=user,
            )
            assert "1" in result["detail"]
            db.refresh(field_a)
            assert field_a.include_in_export == 0

            try:
                delete_managed_table(table_b.id, db, user)
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("folder A edit permission should not delete folder B table")

            try:
                field_config_router.delete_field(field_b.id, db=db, user=user)
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("folder A edit permission should not delete folder B field")
        finally:
            db.close()


def test_data_maintenance_actions_require_matching_folder_actions():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = _session_factory(tmp_path)()
        try:
            project, _, folder_a, _, user, table_a, table_b, _ = _seed_catalog(db)
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            task = ImportTaskLog(
                project_id=project.id,
                import_batch_no="IMP_ACTION_A",
                table_config_id=table_a.id,
                datasource_id=table_a.datasource_id,
                import_file_name="action.xlsx",
                validation_status="partial",
                import_status="validated",
                operator_user=user.username,
            )
            task_b = ImportTaskLog(
                project_id=project.id,
                import_batch_no="IMP_ACTION_B",
                table_config_id=table_b.id,
                datasource_id=table_b.datasource_id,
                import_file_name="action-b.xlsx",
                validation_status="partial",
                import_status="validated",
                operator_user=user.username,
            )
            db.add(task)
            db.add(task_b)
            export_path = tmp_path / "async-export.xlsx"
            export_path.write_bytes(b"ok")
            export_task = ExportTask(
                project_id=project.id,
                task_id="ETK_ACTION_A",
                table_config_id=table_a.id,
                datasource_id=table_a.datasource_id,
                export_type="all",
                status="completed",
                file_name=export_path.name,
                file_path=str(export_path),
                operator_user=user.username,
            )
            db.add(export_task)
            db.commit()

            assert get_import_task_detail(db, task.id, user=user)["task_id"] == task.id
            try:
                get_import_task_detail(db, task_b.id, user=user)
            except MaintenanceImportTaskError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("folder A view permission should not expose folder B import task")

            try:
                execute_template_export_action(
                    db,
                    table_config_id=table_a.id,
                    export_dir=str(tmp_path),
                    export_type="all",
                    keyword=None,
                    field_filters=None,
                    unlocked=None,
                    user=user,
                )
            except MaintenanceExportActionError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow export")

            try:
                import_template_upload_action(
                    db,
                    table_config_id=table_a.id,
                    file_name="action.xlsx",
                    content=b"not-a-real-xlsx",
                    upload_dir=str(tmp_path),
                    user=user,
                )
            except MaintenanceImportUploadError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow import upload")

            try:
                execute_inline_update_action(
                    db,
                    table_config_id=table_a.id,
                    changes=[{"pk_values": {"id": "1"}, "updates": {"name": "new"}}],
                    user=user,
                )
            except MaintenanceOnlineActionError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow online edit")

            try:
                execute_import_task_writeback(
                    db,
                    task_id=task.id,
                    upload_dir=str(tmp_path),
                    user=user,
                )
            except MaintenanceImportTaskError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow writeback")

            assert _get_batch_fill_table_and_ds(db, table_a.id, user, action="view")[0].id == table_a.id
            assert _get_smart_fill_table_and_ds(db, table_a.id, user, action="view")[0].id == table_a.id
            for guarded_lookup in (_get_batch_fill_table_and_ds, _get_smart_fill_table_and_ds):
                try:
                    guarded_lookup(db, table_a.id, user, action="edit")
                except HTTPException as exc:
                    assert exc.status_code == 403
                else:
                    raise AssertionError("AI fill apply should require edit permission")

            result = _writeback_single_table(
                db,
                table_a.id,
                changes=[],
                parsed_rule={},
                user=user,
                explanation="",
            )
            assert result["status"] == "error"

            try:
                get_export_task_download_action(db, task_id=export_task.task_id, user=user)
            except MaintenanceExportActionError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow async export download")
            assert list_export_tasks_action(
                db,
                project_id=project.id,
                page=1,
                page_size=20,
                user=user,
            )["total"] == 0

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view", "export", "import", "edit", "writeback"],
                operator="admin",
            )
            db.commit()

            assert get_table_config(db, table_a.id, user, action="export").id == table_a.id
            assert get_table_config(db, table_a.id, user, action="import").id == table_a.id
            assert get_table_config(db, table_a.id, user, action="edit").id == table_a.id
            assert get_table_config(db, table_a.id, user, action="writeback").id == table_a.id
            assert list_export_tasks_action(
                db,
                project_id=project.id,
                page=1,
                page_size=20,
                user=user,
            )["items"][0]["task_id"] == export_task.task_id
            assert get_export_task_download_action(db, task_id=export_task.task_id, user=user).file_path == str(export_path)
            try:
                get_table_config(db, table_b.id, user, action="export")
            except MaintenanceLookupError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("actions on folder A should not allow folder B")
        finally:
            db.close()


def test_approval_creation_and_execution_recheck_table_actions():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, _, folder_a, _, user, table_a, _, _ = _seed_catalog(db)
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            try:
                create_approval(
                    ApprovalCreateRequest(
                        table_config_id=table_a.id,
                        request_type="inline_update",
                        request_data_json='{"changes": []}',
                    ),
                    db=db,
                    user=user,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("view-only permission should not allow edit approval creation")

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view", "edit"],
                operator="admin",
            )
            db.commit()

            created = create_approval(
                ApprovalCreateRequest(
                    table_config_id=table_a.id,
                    request_type="inline_update",
                    request_data_json='{"changes": [{"pk_values": {"id": "1"}, "updates": {"name": "new"}}]}',
                ),
                db=db,
                user=user,
            )
            approval = db.query(ApprovalRequest).filter(ApprovalRequest.id == created["id"]).first()
            assert approval is not None

            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(user.id),
                actions=["view"],
                operator="admin",
            )
            db.commit()

            try:
                execute_approved_operation(db, approval=approval)
            except ApprovalExecutionError as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("approval execution should recheck requester's current edit permission")
        finally:
            db.close()


def test_approval_review_scope_follows_folder_approve_permission():
    with tempfile.TemporaryDirectory() as tmp:
        db = _session_factory(Path(tmp))()
        try:
            project, _, folder_a, _, requester, table_a, table_b, _ = _seed_catalog(db)
            reviewer = UserAccount(
                id=202,
                username="ops_reviewer",
                password_hash="x",
                role="operator",
                status="enabled",
            )
            db.add(reviewer)
            db.flush()
            db.add(UserDatasourcePermission(user_id=reviewer.id, datasource_id=table_a.datasource_id))
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(requester.id),
                actions=["view", "edit"],
                operator="admin",
            )
            upsert_folder_permission(
                db,
                project_id=project.id,
                folder_id=folder_a.id,
                subject_type="user",
                subject_id=str(reviewer.id),
                actions=["view", "approve"],
                operator="admin",
            )
            db.commit()

            created = create_approval(
                ApprovalCreateRequest(
                    table_config_id=table_a.id,
                    request_type="inline_update",
                    request_data_json='{"changes": [{"pk_values": {"id": "1"}, "updates": {"name": "new"}}]}',
                ),
                db=db,
                user=requester,
            )
            approval_a = db.query(ApprovalRequest).filter(ApprovalRequest.id == created["id"]).one()
            approval_b = ApprovalRequest(
                table_config_id=table_b.id,
                request_type="inline_update",
                request_data_json='{"changes": []}',
                requested_by=requester.username,
                status="pending",
                structure_hash_at_request=table_b.structure_version_hash,
            )
            db.add(approval_b)
            db.commit()

            result = list_approvals(status="pending", page=1, page_size=20, db=db, user=reviewer)
            visible_ids = {item["id"] for item in result["items"]}
            assert approval_a.id in visible_ids
            assert approval_b.id not in visible_ids
            assert next(item for item in result["items"] if item["id"] == approval_a.id)["can_review"] is True

            detail = get_approval_detail(approval_a.id, db=db, user=reviewer)
            assert detail["id"] == approval_a.id
            assert detail["can_review"] is True

            try:
                get_approval_detail(approval_b.id, db=db, user=reviewer)
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("reviewer should not see approval for another folder")

            reject_result = reject_request(
                approval_a.id,
                ApprovalRejectRequest(reject_reason="scope ok"),
                db=db,
                user=reviewer,
            )
            assert reject_result["status"] == "rejected"

            try:
                reject_request(
                    approval_b.id,
                    ApprovalRejectRequest(reject_reason="blocked"),
                    db=db,
                    user=reviewer,
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("reviewer should not reject approval for another folder")
        finally:
            db.close()


if __name__ == "__main__":
    test_data_maintenance_catalog_only_lists_authorized_folder_tables()
    test_root_folder_grant_can_read_unfoldered_legacy_tables()
    test_data_maintenance_actions_require_matching_folder_actions()
    test_approval_creation_and_execution_recheck_table_actions()
    test_approval_review_scope_follows_folder_approve_permission()
