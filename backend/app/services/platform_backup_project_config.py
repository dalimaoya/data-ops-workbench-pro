"""Project-space and project-memory backup helpers."""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    FormFillTask,
    FormSubmission,
    ProjectFolder,
    ProjectFolderPermission,
    ProjectForm,
    ProjectMemoryEntry,
    ProjectResourceBinding,
    ProjectSpace,
)


PROJECT_SPACES_FILE = "project_spaces.json"
PROJECT_FOLDERS_FILE = "project_folders.json"
PROJECT_FOLDER_PERMISSIONS_FILE = "project_folder_permissions.json"
PROJECT_RESOURCE_BINDINGS_FILE = "project_resource_bindings.json"
PROJECT_MEMORY_ENTRIES_FILE = "project_memory_entries.json"
PROJECT_FORMS_FILE = "project_forms.json"
FORM_FILL_TASKS_FILE = "form_fill_tasks.json"
FORM_SUBMISSIONS_FILE = "form_submissions.json"


def _parse_dt(value):
    if not value or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def _json_dt(value) -> Optional[str]:
    return str(value) if value else None


def _read_json(config_dir: str, filename: str) -> list[dict]:
    path = os.path.join(config_dir, filename)
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _write_json(config_dir: str, filename: str, data: list[dict]) -> None:
    with open(os.path.join(config_dir, filename), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def _id_kwargs(row: dict) -> dict:
    row_id = row.get("id")
    return {"id": row_id} if row_id is not None else {}


def _audit_kwargs(row: dict) -> dict:
    payload = {
        "created_by": row.get("created_by") or "restore",
        "updated_by": row.get("updated_by") or "restore",
        "is_deleted": row.get("is_deleted", 0),
    }
    created_at = _parse_dt(row.get("created_at"))
    updated_at = _parse_dt(row.get("updated_at"))
    if created_at:
        payload["created_at"] = created_at
    if updated_at:
        payload["updated_at"] = updated_at
    return payload


def _folder_sort_key(row: dict) -> tuple[int, int, int]:
    path = str(row.get("path") or "/")
    depth = 0 if path == "/" else len([part for part in path.split("/") if part])
    has_parent = 0 if row.get("parent_id") is None else 1
    return (has_parent, depth, int(row.get("id") or 0))


def export_project_config(db: Session, config_dir: str) -> dict:
    """Export project spaces, folders, bindings, and AI project memory."""
    project_rows = db.query(ProjectSpace).filter(ProjectSpace.is_deleted == 0).order_by(ProjectSpace.id).all()
    project_list = []
    for project in project_rows:
        project_list.append({
            "id": project.id,
            "project_code": project.project_code,
            "project_name": project.project_name,
            "project_type": project.project_type,
            "status": project.status,
            "owner_user": project.owner_user,
            "default_datasource_id": project.default_datasource_id,
            "remark": project.remark,
            "created_by": project.created_by,
            "created_at": _json_dt(project.created_at),
            "updated_by": project.updated_by,
            "updated_at": _json_dt(project.updated_at),
            "is_deleted": project.is_deleted,
        })
    _write_json(config_dir, PROJECT_SPACES_FILE, project_list)

    folder_rows = db.query(ProjectFolder).filter(ProjectFolder.is_deleted == 0).order_by(ProjectFolder.id).all()
    folder_list = []
    for folder in folder_rows:
        folder_list.append({
            "id": folder.id,
            "project_id": folder.project_id,
            "parent_id": folder.parent_id,
            "folder_name": folder.folder_name,
            "folder_type": folder.folder_type,
            "path": folder.path,
            "sort_no": folder.sort_no,
            "remark": folder.remark,
            "created_by": folder.created_by,
            "created_at": _json_dt(folder.created_at),
            "updated_by": folder.updated_by,
            "updated_at": _json_dt(folder.updated_at),
            "is_deleted": folder.is_deleted,
        })
    _write_json(config_dir, PROJECT_FOLDERS_FILE, folder_list)

    permission_rows = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.is_deleted == 0
    ).order_by(ProjectFolderPermission.id).all()
    permission_list = []
    for permission in permission_rows:
        permission_list.append({
            "id": permission.id,
            "project_id": permission.project_id,
            "folder_id": permission.folder_id,
            "subject_type": permission.subject_type,
            "subject_id": permission.subject_id,
            "actions_json": permission.actions_json,
            "status": permission.status,
            "remark": permission.remark,
            "created_by": permission.created_by,
            "created_at": _json_dt(permission.created_at),
            "updated_by": permission.updated_by,
            "updated_at": _json_dt(permission.updated_at),
            "is_deleted": permission.is_deleted,
        })
    _write_json(config_dir, PROJECT_FOLDER_PERMISSIONS_FILE, permission_list)

    binding_rows = db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.is_deleted == 0
    ).order_by(ProjectResourceBinding.id).all()
    binding_list = []
    for binding in binding_rows:
        binding_list.append({
            "id": binding.id,
            "project_id": binding.project_id,
            "folder_id": binding.folder_id,
            "resource_type": binding.resource_type,
            "resource_id": binding.resource_id,
            "display_name": binding.display_name,
            "sort_no": binding.sort_no,
            "created_by": binding.created_by,
            "created_at": _json_dt(binding.created_at),
            "updated_by": binding.updated_by,
            "updated_at": _json_dt(binding.updated_at),
            "is_deleted": binding.is_deleted,
        })
    _write_json(config_dir, PROJECT_RESOURCE_BINDINGS_FILE, binding_list)

    memory_rows = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.is_deleted == 0
    ).order_by(ProjectMemoryEntry.id).all()
    memory_list = []
    for memory in memory_rows:
        memory_list.append({
            "id": memory.id,
            "project_id": memory.project_id,
            "folder_id": memory.folder_id,
            "memory_type": memory.memory_type,
            "memory_key": memory.memory_key,
            "memory_value": memory.memory_value,
            "aliases_json": memory.aliases_json,
            "source_type": memory.source_type,
            "confidence": memory.confidence,
            "status": memory.status,
            "usage_count": memory.usage_count,
            "last_used_at": _json_dt(memory.last_used_at),
            "remark": memory.remark,
            "created_by": memory.created_by,
            "created_at": _json_dt(memory.created_at),
            "updated_by": memory.updated_by,
            "updated_at": _json_dt(memory.updated_at),
            "is_deleted": memory.is_deleted,
        })
    _write_json(config_dir, PROJECT_MEMORY_ENTRIES_FILE, memory_list)

    form_rows = db.query(ProjectForm).filter(ProjectForm.is_deleted == 0).order_by(ProjectForm.id).all()
    form_list = []
    for form in form_rows:
        form_list.append({
            "id": form.id,
            "project_id": form.project_id,
            "folder_id": form.folder_id,
            "table_config_id": form.table_config_id,
            "form_code": form.form_code,
            "form_name": form.form_name,
            "form_type": form.form_type,
            "form_schema_json": form.form_schema_json,
            "submit_mode": form.submit_mode,
            "status": form.status,
            "remark": form.remark,
            "created_by": form.created_by,
            "created_at": _json_dt(form.created_at),
            "updated_by": form.updated_by,
            "updated_at": _json_dt(form.updated_at),
            "is_deleted": form.is_deleted,
        })
    _write_json(config_dir, PROJECT_FORMS_FILE, form_list)

    task_rows = db.query(FormFillTask).filter(FormFillTask.is_deleted == 0).order_by(FormFillTask.id).all()
    task_list = []
    for task in task_rows:
        task_list.append({
            "id": task.id,
            "project_id": task.project_id,
            "form_id": task.form_id,
            "task_code": task.task_code,
            "task_name": task.task_name,
            "target_folder_ids_json": task.target_folder_ids_json,
            "cycle_type": task.cycle_type,
            "due_at": _json_dt(task.due_at),
            "status": task.status,
            "submit_policy": task.submit_policy,
            "remark": task.remark,
            "created_by": task.created_by,
            "created_at": _json_dt(task.created_at),
            "updated_by": task.updated_by,
            "updated_at": _json_dt(task.updated_at),
            "is_deleted": task.is_deleted,
        })
    _write_json(config_dir, FORM_FILL_TASKS_FILE, task_list)

    submission_rows = db.query(FormSubmission).filter(FormSubmission.is_deleted == 0).order_by(FormSubmission.id).all()
    submission_list = []
    for submission in submission_rows:
        submission_list.append({
            "id": submission.id,
            "project_id": submission.project_id,
            "task_id": submission.task_id,
            "form_id": submission.form_id,
            "folder_id": submission.folder_id,
            "submission_code": submission.submission_code,
            "submitter_user": submission.submitter_user,
            "status": submission.status,
            "data_json": submission.data_json,
            "diff_json": submission.diff_json,
            "validation_result_json": submission.validation_result_json,
            "writeback_batch_no": submission.writeback_batch_no,
            "submitted_at": _json_dt(submission.submitted_at),
            "reviewed_by": submission.reviewed_by,
            "reviewed_at": _json_dt(submission.reviewed_at),
            "review_comment": submission.review_comment,
            "created_by": submission.created_by,
            "created_at": _json_dt(submission.created_at),
            "updated_by": submission.updated_by,
            "updated_at": _json_dt(submission.updated_at),
            "is_deleted": submission.is_deleted,
        })
    _write_json(config_dir, FORM_SUBMISSIONS_FILE, submission_list)

    return {
        "project_spaces": len(project_list),
        "project_folders": len(folder_list),
        "project_folder_permissions": len(permission_list),
        "project_resource_bindings": len(binding_list),
        "project_memory_entries": len(memory_list),
        "project_forms": len(form_list),
        "form_fill_tasks": len(task_list),
        "form_submissions": len(submission_list),
    }


def restore_project_config_overwrite(db: Session, config_dir: str) -> None:
    """Restore project-space data in overwrite mode, preserving backup ids."""
    project_data = _read_json(config_dir, PROJECT_SPACES_FILE)
    folder_data = _read_json(config_dir, PROJECT_FOLDERS_FILE)
    permission_data = _read_json(config_dir, PROJECT_FOLDER_PERMISSIONS_FILE)
    binding_data = _read_json(config_dir, PROJECT_RESOURCE_BINDINGS_FILE)
    memory_data = _read_json(config_dir, PROJECT_MEMORY_ENTRIES_FILE)
    form_data = _read_json(config_dir, PROJECT_FORMS_FILE)
    task_data = _read_json(config_dir, FORM_FILL_TASKS_FILE)
    submission_data = _read_json(config_dir, FORM_SUBMISSIONS_FILE)
    if not any((project_data, folder_data, permission_data, binding_data, memory_data, form_data, task_data, submission_data)):
        return

    db.query(FormSubmission).delete()
    db.query(FormFillTask).delete()
    db.query(ProjectForm).delete()
    db.query(ProjectMemoryEntry).delete()
    db.query(ProjectResourceBinding).delete()
    db.query(ProjectFolderPermission).delete()
    db.query(ProjectFolder).delete()
    db.query(ProjectSpace).delete()

    for project in project_data:
        if not project.get("project_code"):
            continue
        db.add(ProjectSpace(
            **_id_kwargs(project),
            project_code=project["project_code"],
            project_name=project.get("project_name") or project["project_code"],
            project_type=project.get("project_type", "operations"),
            status=project.get("status", "enabled"),
            owner_user=project.get("owner_user"),
            default_datasource_id=project.get("default_datasource_id"),
            remark=project.get("remark"),
            **_audit_kwargs(project),
        ))
    db.flush()

    for folder in sorted(folder_data, key=_folder_sort_key):
        if not folder.get("project_id") or not folder.get("path"):
            continue
        db.add(ProjectFolder(
            **_id_kwargs(folder),
            project_id=folder["project_id"],
            parent_id=folder.get("parent_id"),
            folder_name=folder.get("folder_name") or folder["path"],
            folder_type=folder.get("folder_type", "data"),
            path=folder["path"],
            sort_no=folder.get("sort_no", 0),
            remark=folder.get("remark"),
            **_audit_kwargs(folder),
        ))
    db.flush()

    for permission in permission_data:
        if not permission.get("project_id") or not permission.get("subject_type") or not permission.get("subject_id"):
            continue
        db.add(ProjectFolderPermission(
            **_id_kwargs(permission),
            project_id=permission["project_id"],
            folder_id=permission.get("folder_id"),
            subject_type=permission["subject_type"],
            subject_id=str(permission["subject_id"]),
            actions_json=permission.get("actions_json") or "[]",
            status=permission.get("status", "enabled"),
            remark=permission.get("remark"),
            **_audit_kwargs(permission),
        ))

    for form in form_data:
        if not form.get("project_id") or not form.get("form_code") or not form.get("table_config_id"):
            continue
        db.add(ProjectForm(
            **_id_kwargs(form),
            project_id=form["project_id"],
            folder_id=form.get("folder_id"),
            table_config_id=form["table_config_id"],
            form_code=form["form_code"],
            form_name=form.get("form_name") or form["form_code"],
            form_type=form.get("form_type", "single_table"),
            form_schema_json=form.get("form_schema_json") or "{}",
            submit_mode=form.get("submit_mode", "review_writeback"),
            status=form.get("status", "draft"),
            remark=form.get("remark"),
            **_audit_kwargs(form),
        ))

    for task in task_data:
        if not task.get("project_id") or not task.get("form_id") or not task.get("task_code"):
            continue
        db.add(FormFillTask(
            **_id_kwargs(task),
            project_id=task["project_id"],
            form_id=task["form_id"],
            task_code=task["task_code"],
            task_name=task.get("task_name") or task["task_code"],
            target_folder_ids_json=task.get("target_folder_ids_json") or "[]",
            cycle_type=task.get("cycle_type", "once"),
            due_at=_parse_dt(task.get("due_at")),
            status=task.get("status", "draft"),
            submit_policy=task.get("submit_policy", "per_folder"),
            remark=task.get("remark"),
            **_audit_kwargs(task),
        ))

    for submission in submission_data:
        if not submission.get("project_id") or not submission.get("task_id") or not submission.get("form_id") or not submission.get("submission_code"):
            continue
        db.add(FormSubmission(
            **_id_kwargs(submission),
            project_id=submission["project_id"],
            task_id=submission["task_id"],
            form_id=submission["form_id"],
            folder_id=submission.get("folder_id"),
            submission_code=submission["submission_code"],
            submitter_user=submission.get("submitter_user") or "restore",
            status=submission.get("status", "draft"),
            data_json=submission.get("data_json") or "{}",
            diff_json=submission.get("diff_json"),
            validation_result_json=submission.get("validation_result_json"),
            writeback_batch_no=submission.get("writeback_batch_no"),
            submitted_at=_parse_dt(submission.get("submitted_at")),
            reviewed_by=submission.get("reviewed_by"),
            reviewed_at=_parse_dt(submission.get("reviewed_at")),
            review_comment=submission.get("review_comment"),
            **_audit_kwargs(submission),
        ))

    for binding in binding_data:
        if not binding.get("project_id") or not binding.get("resource_type") or binding.get("resource_id") is None:
            continue
        db.add(ProjectResourceBinding(
            **_id_kwargs(binding),
            project_id=binding["project_id"],
            folder_id=binding.get("folder_id"),
            resource_type=binding["resource_type"],
            resource_id=binding["resource_id"],
            display_name=binding.get("display_name"),
            sort_no=binding.get("sort_no", 0),
            **_audit_kwargs(binding),
        ))

    for memory in memory_data:
        if not memory.get("project_id") or not memory.get("memory_type") or not memory.get("memory_key"):
            continue
        if memory.get("memory_value") is None:
            continue
        db.add(ProjectMemoryEntry(
            **_id_kwargs(memory),
            project_id=memory["project_id"],
            folder_id=memory.get("folder_id"),
            memory_type=memory["memory_type"],
            memory_key=memory["memory_key"],
            memory_value=memory["memory_value"],
            aliases_json=memory.get("aliases_json"),
            source_type=memory.get("source_type", "manual"),
            confidence=memory.get("confidence", 1.0),
            status=memory.get("status", "confirmed"),
            usage_count=memory.get("usage_count", 0),
            last_used_at=_parse_dt(memory.get("last_used_at")),
            remark=memory.get("remark"),
            **_audit_kwargs(memory),
        ))
    db.commit()


def restore_project_base_merge(db: Session, config_dir: str) -> tuple[dict[int, int], dict[int, int], dict[int, Optional[int]]]:
    """Merge project spaces and folders before resource records are merged."""
    project_data = _read_json(config_dir, PROJECT_SPACES_FILE)
    folder_data = _read_json(config_dir, PROJECT_FOLDERS_FILE)
    project_id_map: dict[int, int] = {}
    folder_id_map: dict[int, int] = {}
    project_default_datasources: dict[int, Optional[int]] = {}

    for project in project_data:
        old_id = project.get("id")
        code = project.get("project_code")
        if not code:
            continue
        existing = db.query(ProjectSpace).filter(ProjectSpace.project_code == code).first()
        if existing:
            existing.project_name = project.get("project_name") or existing.project_name
            existing.project_type = project.get("project_type", existing.project_type)
            existing.status = project.get("status", existing.status)
            existing.owner_user = project.get("owner_user")
            existing.remark = project.get("remark")
            existing.is_deleted = 0
            existing.updated_by = "restore"
            db.flush()
            current_id = existing.id
        else:
            created = ProjectSpace(
                project_code=code,
                project_name=project.get("project_name") or code,
                project_type=project.get("project_type", "operations"),
                status=project.get("status", "enabled"),
                owner_user=project.get("owner_user"),
                default_datasource_id=None,
                remark=project.get("remark"),
                created_by="restore",
                updated_by="restore",
            )
            db.add(created)
            db.flush()
            current_id = created.id
        if old_id is not None:
            project_id_map[int(old_id)] = current_id
        project_default_datasources[current_id] = project.get("default_datasource_id")
    db.commit()

    for folder in sorted(folder_data, key=_folder_sort_key):
        old_id = folder.get("id")
        old_project_id = folder.get("project_id")
        project_id = project_id_map.get(old_project_id, old_project_id)
        if not project_id or not folder.get("path"):
            continue
        parent_id = folder_id_map.get(folder.get("parent_id")) if folder.get("parent_id") is not None else None
        existing = db.query(ProjectFolder).filter(
            ProjectFolder.project_id == project_id,
            ProjectFolder.path == folder["path"],
        ).first()
        if existing:
            existing.parent_id = parent_id
            existing.folder_name = folder.get("folder_name") or existing.folder_name
            existing.folder_type = folder.get("folder_type", existing.folder_type)
            existing.sort_no = folder.get("sort_no", existing.sort_no)
            existing.remark = folder.get("remark")
            existing.is_deleted = 0
            existing.updated_by = "restore"
            db.flush()
            current_id = existing.id
        else:
            created = ProjectFolder(
                project_id=project_id,
                parent_id=parent_id,
                folder_name=folder.get("folder_name") or folder["path"],
                folder_type=folder.get("folder_type", "data"),
                path=folder["path"],
                sort_no=folder.get("sort_no", 0),
                remark=folder.get("remark"),
                created_by="restore",
                updated_by="restore",
            )
            db.add(created)
            db.flush()
            current_id = created.id
        if old_id is not None:
            folder_id_map[int(old_id)] = current_id
    db.commit()

    return project_id_map, folder_id_map, project_default_datasources


def restore_project_details_merge(
    db: Session,
    config_dir: str,
    *,
    project_id_map: dict[int, int],
    folder_id_map: dict[int, int],
    datasource_id_map: dict[int, int],
    table_id_map: dict[int, int],
    user_id_map: dict[int, int],
    project_default_datasources: dict[int, Optional[int]],
) -> None:
    """Merge project bindings and memory after resource id maps are available."""
    form_id_map: dict[int, int] = {}
    task_id_map: dict[int, int] = {}

    for project_id, old_datasource_id in project_default_datasources.items():
        project = db.query(ProjectSpace).filter(ProjectSpace.id == project_id).first()
        if project is None:
            continue
        if old_datasource_id is None:
            project.default_datasource_id = None
        elif old_datasource_id in datasource_id_map:
            project.default_datasource_id = datasource_id_map[old_datasource_id]
        project.updated_by = "restore"

    form_data = _read_json(config_dir, PROJECT_FORMS_FILE)
    for form in form_data:
        old_id = form.get("id")
        project_id = project_id_map.get(form.get("project_id"), form.get("project_id"))
        table_config_id = table_id_map.get(form.get("table_config_id"), form.get("table_config_id"))
        if not project_id or not table_config_id or not form.get("form_code"):
            continue
        folder_id = folder_id_map.get(form.get("folder_id")) if form.get("folder_id") is not None else None
        existing = db.query(ProjectForm).filter(ProjectForm.form_code == form["form_code"]).first()
        if existing:
            existing.project_id = project_id
            existing.folder_id = folder_id
            existing.table_config_id = table_config_id
            existing.form_name = form.get("form_name") or existing.form_name
            existing.form_type = form.get("form_type", existing.form_type)
            existing.form_schema_json = form.get("form_schema_json") or existing.form_schema_json
            existing.submit_mode = form.get("submit_mode", existing.submit_mode)
            existing.status = form.get("status", existing.status)
            existing.remark = form.get("remark")
            existing.is_deleted = 0
            existing.updated_by = "restore"
            db.flush()
            current_id = existing.id
        else:
            created = ProjectForm(
                project_id=project_id,
                folder_id=folder_id,
                table_config_id=table_config_id,
                form_code=form["form_code"],
                form_name=form.get("form_name") or form["form_code"],
                form_type=form.get("form_type", "single_table"),
                form_schema_json=form.get("form_schema_json") or "{}",
                submit_mode=form.get("submit_mode", "review_writeback"),
                status=form.get("status", "draft"),
                remark=form.get("remark"),
                created_by="restore",
                updated_by="restore",
            )
            db.add(created)
            db.flush()
            current_id = created.id
        if old_id is not None:
            form_id_map[int(old_id)] = current_id

    task_data = _read_json(config_dir, FORM_FILL_TASKS_FILE)
    for task in task_data:
        old_id = task.get("id")
        project_id = project_id_map.get(task.get("project_id"), task.get("project_id"))
        form_id = form_id_map.get(task.get("form_id"), task.get("form_id"))
        if not project_id or not form_id or not task.get("task_code"):
            continue
        target_folder_ids_json = _map_folder_ids_json(task.get("target_folder_ids_json"), folder_id_map)
        existing = db.query(FormFillTask).filter(FormFillTask.task_code == task["task_code"]).first()
        if existing:
            existing.project_id = project_id
            existing.form_id = form_id
            existing.task_name = task.get("task_name") or existing.task_name
            existing.target_folder_ids_json = target_folder_ids_json
            existing.cycle_type = task.get("cycle_type", existing.cycle_type)
            existing.due_at = _parse_dt(task.get("due_at"))
            existing.status = task.get("status", existing.status)
            existing.submit_policy = task.get("submit_policy", existing.submit_policy)
            existing.remark = task.get("remark")
            existing.is_deleted = 0
            existing.updated_by = "restore"
            db.flush()
            current_id = existing.id
        else:
            created = FormFillTask(
                project_id=project_id,
                form_id=form_id,
                task_code=task["task_code"],
                task_name=task.get("task_name") or task["task_code"],
                target_folder_ids_json=target_folder_ids_json,
                cycle_type=task.get("cycle_type", "once"),
                due_at=_parse_dt(task.get("due_at")),
                status=task.get("status", "draft"),
                submit_policy=task.get("submit_policy", "per_folder"),
                remark=task.get("remark"),
                created_by="restore",
                updated_by="restore",
            )
            db.add(created)
            db.flush()
            current_id = created.id
        if old_id is not None:
            task_id_map[int(old_id)] = current_id

    submission_data = _read_json(config_dir, FORM_SUBMISSIONS_FILE)
    for submission in submission_data:
        project_id = project_id_map.get(submission.get("project_id"), submission.get("project_id"))
        task_id = task_id_map.get(submission.get("task_id"), submission.get("task_id"))
        form_id = form_id_map.get(submission.get("form_id"), submission.get("form_id"))
        if not project_id or not task_id or not form_id or not submission.get("submission_code"):
            continue
        folder_id = folder_id_map.get(submission.get("folder_id")) if submission.get("folder_id") is not None else None
        existing = db.query(FormSubmission).filter(
            FormSubmission.submission_code == submission["submission_code"],
        ).first()
        if existing:
            existing.project_id = project_id
            existing.task_id = task_id
            existing.form_id = form_id
            existing.folder_id = folder_id
            existing.submitter_user = submission.get("submitter_user") or existing.submitter_user
            existing.status = submission.get("status", existing.status)
            existing.data_json = submission.get("data_json") or existing.data_json
            existing.diff_json = submission.get("diff_json")
            existing.validation_result_json = submission.get("validation_result_json")
            existing.writeback_batch_no = submission.get("writeback_batch_no")
            existing.submitted_at = _parse_dt(submission.get("submitted_at"))
            existing.reviewed_by = submission.get("reviewed_by")
            existing.reviewed_at = _parse_dt(submission.get("reviewed_at"))
            existing.review_comment = submission.get("review_comment")
            existing.is_deleted = 0
            existing.updated_by = "restore"
        else:
            db.add(FormSubmission(
                project_id=project_id,
                task_id=task_id,
                form_id=form_id,
                folder_id=folder_id,
                submission_code=submission["submission_code"],
                submitter_user=submission.get("submitter_user") or "restore",
                status=submission.get("status", "draft"),
                data_json=submission.get("data_json") or "{}",
                diff_json=submission.get("diff_json"),
                validation_result_json=submission.get("validation_result_json"),
                writeback_batch_no=submission.get("writeback_batch_no"),
                submitted_at=_parse_dt(submission.get("submitted_at")),
                reviewed_by=submission.get("reviewed_by"),
                reviewed_at=_parse_dt(submission.get("reviewed_at")),
                review_comment=submission.get("review_comment"),
                created_by="restore",
                updated_by="restore",
            ))

    binding_data = _read_json(config_dir, PROJECT_RESOURCE_BINDINGS_FILE)
    for binding in binding_data:
        project_id = project_id_map.get(binding.get("project_id"), binding.get("project_id"))
        resource_type = binding.get("resource_type")
        resource_id = _map_resource_id(resource_type, binding.get("resource_id"), datasource_id_map, table_id_map, form_id_map, task_id_map)
        if not project_id or not resource_type or resource_id is None:
            continue
        folder_id = folder_id_map.get(binding.get("folder_id")) if binding.get("folder_id") is not None else None
        existing = db.query(ProjectResourceBinding).filter(
            ProjectResourceBinding.project_id == project_id,
            ProjectResourceBinding.resource_type == resource_type,
            ProjectResourceBinding.resource_id == resource_id,
        ).first()
        if existing:
            existing.folder_id = folder_id
            existing.display_name = binding.get("display_name")
            existing.sort_no = binding.get("sort_no", existing.sort_no)
            existing.is_deleted = 0
            existing.updated_by = "restore"
        else:
            db.add(ProjectResourceBinding(
                project_id=project_id,
                folder_id=folder_id,
                resource_type=resource_type,
                resource_id=resource_id,
                display_name=binding.get("display_name"),
                sort_no=binding.get("sort_no", 0),
                created_by="restore",
                updated_by="restore",
            ))

    permission_data = _read_json(config_dir, PROJECT_FOLDER_PERMISSIONS_FILE)
    for permission in permission_data:
        project_id = project_id_map.get(permission.get("project_id"), permission.get("project_id"))
        if not project_id or not permission.get("subject_type") or not permission.get("subject_id"):
            continue
        folder_id = folder_id_map.get(permission.get("folder_id")) if permission.get("folder_id") is not None else None
        subject_type = permission["subject_type"]
        subject_id = str(permission["subject_id"])
        if subject_type == "user":
            try:
                old_user_id = int(subject_id)
            except Exception:
                continue
            if old_user_id not in user_id_map:
                continue
            subject_id = str(user_id_map[old_user_id])
        existing = db.query(ProjectFolderPermission).filter(
            ProjectFolderPermission.project_id == project_id,
            ProjectFolderPermission.subject_type == subject_type,
            ProjectFolderPermission.subject_id == subject_id,
            ProjectFolderPermission.is_deleted == 0,
        )
        if folder_id is None:
            existing = existing.filter(ProjectFolderPermission.folder_id.is_(None))
        else:
            existing = existing.filter(ProjectFolderPermission.folder_id == folder_id)
        row = existing.first()
        if row:
            row.actions_json = permission.get("actions_json") or row.actions_json
            row.status = permission.get("status", row.status)
            row.remark = permission.get("remark")
            row.is_deleted = 0
            row.updated_by = "restore"
        else:
            db.add(ProjectFolderPermission(
                project_id=project_id,
                folder_id=folder_id,
                subject_type=subject_type,
                subject_id=subject_id,
                actions_json=permission.get("actions_json") or "[]",
                status=permission.get("status", "enabled"),
                remark=permission.get("remark"),
                created_by="restore",
                updated_by="restore",
            ))

    memory_data = _read_json(config_dir, PROJECT_MEMORY_ENTRIES_FILE)
    for memory in memory_data:
        project_id = project_id_map.get(memory.get("project_id"), memory.get("project_id"))
        if not project_id or not memory.get("memory_type") or not memory.get("memory_key"):
            continue
        if memory.get("memory_value") is None:
            continue
        folder_id = folder_id_map.get(memory.get("folder_id")) if memory.get("folder_id") is not None else None
        query = db.query(ProjectMemoryEntry).filter(
            ProjectMemoryEntry.project_id == project_id,
            ProjectMemoryEntry.memory_type == memory["memory_type"],
            ProjectMemoryEntry.memory_key == memory["memory_key"],
            ProjectMemoryEntry.is_deleted == 0,
        )
        if folder_id is None:
            query = query.filter(ProjectMemoryEntry.folder_id.is_(None))
        else:
            query = query.filter(ProjectMemoryEntry.folder_id == folder_id)
        existing = query.first()
        if existing:
            existing.memory_value = memory["memory_value"]
            existing.aliases_json = memory.get("aliases_json")
            existing.source_type = memory.get("source_type", existing.source_type)
            existing.confidence = memory.get("confidence", existing.confidence)
            existing.status = memory.get("status", existing.status)
            existing.usage_count = memory.get("usage_count", existing.usage_count)
            existing.last_used_at = _parse_dt(memory.get("last_used_at"))
            existing.remark = memory.get("remark")
            existing.is_deleted = 0
            existing.updated_by = "restore"
        else:
            db.add(ProjectMemoryEntry(
                project_id=project_id,
                folder_id=folder_id,
                memory_type=memory["memory_type"],
                memory_key=memory["memory_key"],
                memory_value=memory["memory_value"],
                aliases_json=memory.get("aliases_json"),
                source_type=memory.get("source_type", "manual"),
                confidence=memory.get("confidence", 1.0),
                status=memory.get("status", "confirmed"),
                usage_count=memory.get("usage_count", 0),
                last_used_at=_parse_dt(memory.get("last_used_at")),
                remark=memory.get("remark"),
                created_by="restore",
                updated_by="restore",
            ))
    db.commit()


def _map_resource_id(
    resource_type: Optional[str],
    resource_id: Optional[int],
    datasource_id_map: dict[int, int],
    table_id_map: dict[int, int],
    form_id_map: Optional[dict[int, int]] = None,
    task_id_map: Optional[dict[int, int]] = None,
) -> Optional[int]:
    if resource_id is None:
        return None
    if resource_type in {"datasource", "datasource_config"}:
        return datasource_id_map.get(resource_id)
    if resource_type in {"table_config", "table"}:
        return table_id_map.get(resource_id)
    if resource_type in {"form", "project_form"}:
        return (form_id_map or {}).get(resource_id, resource_id)
    if resource_type in {"form_task", "form_fill_task"}:
        return (task_id_map or {}).get(resource_id, resource_id)
    return resource_id


def _map_folder_ids_json(value: Optional[str], folder_id_map: dict[int, int]) -> str:
    try:
        raw_ids = json.loads(value or "[]")
    except Exception:
        raw_ids = []
    mapped: list[int] = []
    for raw_id in raw_ids if isinstance(raw_ids, list) else []:
        try:
            item = int(raw_id)
        except Exception:
            continue
        mapped_id = folder_id_map.get(item, item)
        if mapped_id not in mapped:
            mapped.append(mapped_id)
    return json.dumps(mapped, ensure_ascii=False)
