"""Project space APIs for the compatibility stage."""

from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ProjectFolder, ProjectResourceBinding, ProjectSpace, UserAccount, _now_bjt
from app.services.project_context import DEFAULT_FOLDER_PATH, ensure_default_project, ensure_project_root_folder, resolve_project_id
from app.services.project_permissions import (
    PROJECT_PERMISSION_ACTIONS,
    ProjectPermissionError,
    VALID_ROLES as SYSTEM_ROLE_KEYS,
    delete_folder_permission,
    has_folder_permission,
    list_folder_permissions,
    list_permitted_folder_ids,
    list_visible_folder_ids,
    permission_to_item,
    resolve_user_folder_actions,
    update_folder_permission,
    upsert_folder_permission,
)
from app.utils.audit import log_operation
from app.utils.auth import get_current_user, require_role
from app.i18n import t

router = APIRouter(prefix="/api/projects", tags=["项目空间"])

# Roles whose project/folder listing is filtered to only what they're granted on.
# Higher-trust roles (operator/admin/superadmin) keep full structure visibility.
_SCOPED_LIST_ROLES = {"filler", "viewer"}


def _should_scope_listing(user) -> bool:
    """低信任主体的结构列表收窄:系统 filler/viewer,以及任何自定义(非系统)角色。
    高信任系统角色(superadmin/admin/operator)保持全量结构可见 —— 对原 5 角色逐位等价;
    P1 引入的自定义角色按定义是非 admin 低信任主体,同样收窄,避免其枚举到全部项目/目录结构。"""
    if not user:
        return False
    if user.role in _SCOPED_LIST_ROLES:
        return True
    return user.role not in SYSTEM_ROLE_KEYS


class FolderPermissionPayload(BaseModel):
    folder_id: Optional[int] = None
    subject_type: str = Field(..., pattern="^(user|role)$")
    subject_id: str = Field(..., min_length=1, max_length=64)
    actions: List[str] = Field(..., min_length=1)
    remark: Optional[str] = None


class FolderPermissionUpdatePayload(BaseModel):
    actions: List[str] = Field(..., min_length=1)
    status: Optional[str] = Field(None, pattern="^(enabled|disabled)$")
    remark: Optional[str] = None


class ProjectCreatePayload(BaseModel):
    project_name: str = Field(..., min_length=1, max_length=128)
    project_type: str = Field("operations", max_length=32)
    remark: Optional[str] = Field(None, max_length=500)
    default_datasource_id: Optional[int] = None


class ProjectUpdatePayload(BaseModel):
    project_name: Optional[str] = Field(None, min_length=1, max_length=128)
    project_type: Optional[str] = Field(None, max_length=32)
    status: Optional[str] = Field(None, pattern="^(enabled|disabled)$")
    remark: Optional[str] = Field(None, max_length=500)
    default_datasource_id: Optional[int] = None


def _project_to_item(project: ProjectSpace) -> dict:
    return {
        "id": project.id,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "project_type": project.project_type,
        "status": project.status,
        "owner_user": project.owner_user,
        "default_datasource_id": project.default_datasource_id,
        "remark": project.remark,
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "updated_at": project.updated_at.isoformat() if project.updated_at else None,
    }


def _folder_to_item(folder: ProjectFolder) -> dict:
    return {
        "id": folder.id,
        "project_id": folder.project_id,
        "parent_id": folder.parent_id,
        "folder_name": folder.folder_name,
        "folder_type": folder.folder_type,
        "path": folder.path,
        "sort_no": folder.sort_no,
        "remark": folder.remark,
    }


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


def _raise_permission_error(exc: ProjectPermissionError) -> None:
    raise HTTPException(exc.status_code, str(exc))


@router.get("")
def list_projects(
    keyword: Optional[str] = None,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    ensure_default_project(db)
    query = db.query(ProjectSpace).filter(ProjectSpace.is_deleted == 0)
    if status:
        query = query.filter(ProjectSpace.status == status)
    if keyword:
        query = query.filter(ProjectSpace.project_name.contains(keyword))
    rows = query.order_by(ProjectSpace.id.asc()).all()
    # Low-trust roles (填报/查看) only see projects where they hold at least one
    # folder grant — closes the "any user enumerates every project" disclosure and
    # keeps their scope picker clean. Operator/admin keep full structure visibility
    # (their ops tools are coarse role-gated, not folder-scoped).
    if _should_scope_listing(user):
        rows = [p for p in rows if list_visible_folder_ids(db, user=user, project_id=p.id)]
    return {"items": [_project_to_item(row) for row in rows]}


@router.get("/default")
def get_default_project(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    project = ensure_default_project(db)
    db.commit()
    root_folder = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project.id,
        ProjectFolder.parent_id.is_(None),
        ProjectFolder.is_deleted == 0,
    ).first()
    item = _project_to_item(project)
    item["root_folder_id"] = root_folder.id if root_folder else None
    return item


@router.post("")
def create_project(
    body: ProjectCreatePayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """新建项目空间(管理员):自动生成 project_code 并建默认根目录。"""
    ensure_default_project(db)
    # P6: 超出 license max_projects 时拦新建;无 license / legacy_open 下为 no-op(== 今天)
    from app.domains.license.gate import enforce_capacity
    enforce_capacity(db, "projects")
    project = ProjectSpace(
        project_code=f"PRJ_{uuid.uuid4().hex[:12].upper()}",
        project_name=body.project_name.strip(),
        project_type=body.project_type or "operations",
        status="enabled",
        owner_user=_username(user),
        default_datasource_id=body.default_datasource_id,
        remark=body.remark,
    )
    db.add(project)
    db.flush()  # assign project.id before creating the root folder
    ensure_project_root_folder(db, project.id)
    log_operation(db, "项目空间", "新建项目", "success", target_id=project.id,
                  target_code=project.project_code, target_name=project.project_name,
                  message=f"新建项目：{project.project_name}", operator=_username(user),
                  project_id=project.id)
    db.commit()
    db.refresh(project)
    return _project_to_item(project)


@router.put("/{project_id}")
def update_project(
    project_id: int,
    body: ProjectUpdatePayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """改项目名/类型/状态/备注/默认数据源(管理员)。"""
    project = db.query(ProjectSpace).filter(
        ProjectSpace.id == project_id, ProjectSpace.is_deleted == 0,
    ).first()
    if project is None:
        raise HTTPException(404, t("project.not_found"))
    if body.project_name is not None:
        project.project_name = body.project_name.strip()
    if body.project_type is not None:
        project.project_type = body.project_type
    if body.status is not None:
        project.status = body.status
    if body.remark is not None:
        project.remark = body.remark
    if body.default_datasource_id is not None:
        project.default_datasource_id = body.default_datasource_id
    project.updated_at = _now_bjt()
    log_operation(db, "项目空间", "修改项目", "success", target_id=project.id,
                  target_code=project.project_code, target_name=project.project_name,
                  message=f"修改项目：{project.project_name}", operator=_username(user),
                  project_id=project.id)
    db.commit()
    db.refresh(project)
    return _project_to_item(project)


@router.get("/{project_id}/folders")
def list_project_folders(
    project_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    resolved_project_id = resolve_project_id(db, project_id)
    ensure_project_root_folder(db, resolved_project_id)
    db.commit()
    rows = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == resolved_project_id,
        ProjectFolder.is_deleted == 0,
    ).order_by(ProjectFolder.path.asc(), ProjectFolder.sort_no.asc(), ProjectFolder.id.asc()).all()
    # Low-trust roles (填报/查看) only see folders they hold a grant on (+descendants),
    # so the scope picker offers only folders they can actually act in.
    if _should_scope_listing(user):
        visible = set(list_visible_folder_ids(db, user=user, project_id=resolved_project_id))
        rows = [row for row in rows if row.id in visible]
    return {"items": [_folder_to_item(row) for row in rows]}


class FolderCreateRequest(BaseModel):
    folder_name: str = Field(..., min_length=1, max_length=128)
    parent_id: Optional[int] = None
    folder_type: str = "data"
    remark: Optional[str] = None


class FolderUpdateRequest(BaseModel):
    folder_name: Optional[str] = Field(None, min_length=1, max_length=128)
    remark: Optional[str] = None


def _get_project_folder(db: Session, project_id: int, folder_id: int) -> ProjectFolder:
    folder = db.query(ProjectFolder).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    if folder is None:
        raise HTTPException(404, "目录不存在")
    return folder


@router.post("/{project_id}/folders")
def create_project_folder(
    project_id: int,
    body: FolderCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """新建目录(库表纳管/数据目录树)。path 用不透明唯一串,层级靠 parent_id。"""
    resolved_project_id = resolve_project_id(db, project_id)
    ensure_project_root_folder(db, resolved_project_id)
    base_path = "/"
    if body.parent_id:
        parent = _get_project_folder(db, resolved_project_id, body.parent_id)
        base_path = parent.path
    folder = ProjectFolder(
        project_id=resolved_project_id,
        parent_id=body.parent_id,
        folder_name=body.folder_name.strip(),
        folder_type=(body.folder_type or "data"),
        path=f"{base_path}{uuid.uuid4().hex[:10]}/",
        sort_no=0,
        remark=body.remark,
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(folder)
    db.flush()
    log_operation(db, "项目空间", "新建目录", "success", target_id=folder.id,
                  target_name=folder.folder_name, message=f"新建目录：{folder.folder_name}",
                  operator=_username(user), project_id=resolved_project_id)
    db.commit()
    db.refresh(folder)
    return _folder_to_item(folder)


@router.put("/{project_id}/folders/{folder_id}")
def update_project_folder(
    project_id: int,
    folder_id: int,
    body: FolderUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """重命名目录 / 改备注。"""
    resolved_project_id = resolve_project_id(db, project_id)
    folder = _get_project_folder(db, resolved_project_id, folder_id)
    if folder.path == DEFAULT_FOLDER_PATH:
        raise HTTPException(400, "根目录不可重命名")
    if body.folder_name:
        folder.folder_name = body.folder_name.strip()
    if body.remark is not None:
        folder.remark = body.remark
    folder.updated_by = _username(user)
    folder.updated_at = _now_bjt()
    log_operation(db, "项目空间", "重命名目录", "success", target_id=folder.id,
                  target_name=folder.folder_name, message=f"重命名目录：{folder.folder_name}",
                  operator=_username(user), project_id=resolved_project_id)
    db.commit()
    db.refresh(folder)
    return _folder_to_item(folder)


@router.delete("/{project_id}/folders/{folder_id}")
def delete_project_folder(
    project_id: int,
    folder_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """删除目录(连同子目录);目录下绑定的资源(库表/表单等)移到未归类。"""
    resolved_project_id = resolve_project_id(db, project_id)
    folder = _get_project_folder(db, resolved_project_id, folder_id)
    if folder.path == DEFAULT_FOLDER_PATH:
        raise HTTPException(400, "根目录不可删除")
    # 收集该目录 + 全部后代
    all_folders = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == resolved_project_id,
        ProjectFolder.is_deleted == 0,
    ).all()
    child_map: dict[int, list[int]] = {}
    for f in all_folders:
        if f.parent_id is not None:
            child_map.setdefault(f.parent_id, []).append(f.id)
    to_delete: list[int] = []
    stack = [folder.id]
    while stack:
        fid = stack.pop()
        to_delete.append(fid)
        stack.extend(child_map.get(fid, []))
    now = _now_bjt()
    db.query(ProjectFolder).filter(ProjectFolder.id.in_(to_delete)).update(
        {ProjectFolder.is_deleted: 1, ProjectFolder.updated_by: _username(user), ProjectFolder.updated_at: now},
        synchronize_session=False,
    )
    # 解绑这些目录下的资源 → 未归类(folder_id=None)
    db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.folder_id.in_(to_delete),
        ProjectResourceBinding.is_deleted == 0,
    ).update({ProjectResourceBinding.folder_id: None}, synchronize_session=False)
    log_operation(db, "项目空间", "删除目录", "success", target_id=folder.id,
                  target_name=folder.folder_name,
                  message=f"删除目录：{folder.folder_name}(含子目录 {len(to_delete)} 个)",
                  operator=_username(user), project_id=resolved_project_id)
    db.commit()
    return {"detail": "已删除", "deleted_folder_count": len(to_delete)}


@router.get("/{project_id}/folder-permissions/actions")
def get_folder_permission_actions(
    project_id: int,
    user: UserAccount = Depends(get_current_user),
):
    return {"items": list(PROJECT_PERMISSION_ACTIONS)}


@router.get("/{project_id}/folder-permissions")
def list_project_folder_permissions(
    project_id: int,
    folder_id: Optional[int] = None,
    include_project_scope: bool = True,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        rows = list_folder_permissions(
            db,
            project_id=project_id,
            folder_id=folder_id,
            include_project_scope=include_project_scope,
        )
        return {"items": [permission_to_item(row) for row in rows]}
    except ProjectPermissionError as exc:
        _raise_permission_error(exc)


@router.post("/{project_id}/folder-permissions")
def save_project_folder_permission(
    project_id: int,
    body: FolderPermissionPayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        row = upsert_folder_permission(
            db,
            project_id=project_id,
            folder_id=body.folder_id,
            subject_type=body.subject_type,
            subject_id=body.subject_id,
            actions=body.actions,
            operator=_username(user),
            remark=body.remark,
        )
        log_operation(
            db,
            "项目空间",
            "保存文件夹授权",
            "success",
            target_id=row.id,
            target_code=row.subject_type,
            target_name=row.subject_id,
            message=f"保存项目文件夹授权：{row.subject_type}:{row.subject_id}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return permission_to_item(row)
    except ProjectPermissionError as exc:
        db.rollback()
        _raise_permission_error(exc)


@router.put("/{project_id}/folder-permissions/{permission_id}")
def update_project_folder_permission(
    project_id: int,
    permission_id: int,
    body: FolderPermissionUpdatePayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        row = update_folder_permission(
            db,
            permission_id=permission_id,
            actions=body.actions,
            status=body.status,
            remark=body.remark,
            operator=_username(user),
        )
        if row.project_id != project_id:
            raise ProjectPermissionError(404, t("projects.folder_permission_not_found"))
        log_operation(
            db,
            "项目空间",
            "更新文件夹授权",
            "success",
            target_id=row.id,
            target_code=row.subject_type,
            target_name=row.subject_id,
            message=f"更新项目文件夹授权：{row.subject_type}:{row.subject_id}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return permission_to_item(row)
    except ProjectPermissionError as exc:
        db.rollback()
        _raise_permission_error(exc)


@router.delete("/{project_id}/folder-permissions/{permission_id}")
def delete_project_folder_permission(
    project_id: int,
    permission_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        row = delete_folder_permission(db, permission_id=permission_id, operator=_username(user))
        if row.project_id != project_id:
            raise ProjectPermissionError(404, t("projects.folder_permission_not_found"))
        log_operation(
            db,
            "项目空间",
            "删除文件夹授权",
            "success",
            target_id=row.id,
            target_code=row.subject_type,
            target_name=row.subject_id,
            message=f"删除项目文件夹授权：{row.subject_type}:{row.subject_id}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return {"success": True}
    except ProjectPermissionError as exc:
        db.rollback()
        _raise_permission_error(exc)


@router.get("/{project_id}/folder-permissions/effective")
def get_effective_folder_permissions(
    project_id: int,
    folder_id: Optional[int] = None,
    action: str = "view",
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    actions = sorted(resolve_user_folder_actions(
        db,
        user=user,
        project_id=project_id,
        folder_id=folder_id,
    ))
    permitted_folder_ids = list_permitted_folder_ids(
        db,
        user=user,
        project_id=project_id,
        action=action,
    )
    return {
        "actions": actions,
        "action": action,
        "allowed": has_folder_permission(
            db,
            user=user,
            project_id=project_id,
            folder_id=folder_id,
            action=action,
        ),
        "permitted_folder_ids": permitted_folder_ids,
    }
