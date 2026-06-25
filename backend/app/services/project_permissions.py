"""Project folder permission helpers.

The first permission stage keeps the model deliberately small:
global platform roles remain the upper bound, while project folder grants
decide the resource scope for non-admin users.
"""

from __future__ import annotations

import json
from typing import Iterable, Optional

from sqlalchemy import and_, false, or_
from sqlalchemy.orm import Session

from app.models import (
    ProjectFolder,
    ProjectFolderPermission,
    ProjectResourceBinding,
    ProjectSpace,
    Role,
    TableConfig,
    UserAccount,
    _now_bjt,
)
from app.i18n import t


PROJECT_PERMISSION_ACTIONS = (
    "view",
    "export",
    "import",
    "edit",
    "writeback",
    "rollback",
    "restore_scene",
    "manage_memory",
    "manage_permission",
    "fill",
    "submit",
    "approve",
    "manage_form",
)

ROLE_ACTION_LIMITS = {
    "superadmin": set(PROJECT_PERMISSION_ACTIONS),
    "admin": set(PROJECT_PERMISSION_ACTIONS),
    "operator": {
        "view",
        "export",
        "import",
        "edit",
        "writeback",
        "manage_memory",
        "fill",
        "submit",
        "approve",
        "manage_form",
    },
    # Dedicated filling role (数据填报): can see, fill and submit forms, but no
    # data-ops, export or approval. Like operator it still needs explicit folder
    # grants — the ceiling only caps what a grant can ever resolve to.
    "filler": {"view", "fill", "submit"},
    "viewer": {"view", "export"},
}

VALID_SUBJECT_TYPES = {"user", "role"}
VALID_ROLES = set(ROLE_ACTION_LIMITS)
# 仅这两个系统键允许"管理员域全开";自定义角色一律非 admin 域(数据无关的硬不变式)。
_ADMIN_ROLE_KEYS = {"superadmin", "admin"}
# data_scope='all' 不会自动下放的"权威类"动作:审批权属职责分离(SoD),须显式 folder 授权或命名审批节点指派,
# 绝不随"数据范围=全部"这种粗粒度设置一并授予(政企合规诉求)。manage_permission 另由 require_role(admin) 双重把守,不在此列。
_DATA_SCOPE_GLOBAL_EXCLUDED = {"approve"}


class ProjectPermissionError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def normalize_actions(actions: Iterable[str]) -> list[str]:
    normalized: list[str] = []
    for action in actions:
        value = str(action or "").strip()
        if not value:
            continue
        if value not in PROJECT_PERMISSION_ACTIONS:
            raise ProjectPermissionError(400, t("project_permission.unsupported_action", value=value))
        if value not in normalized:
            normalized.append(value)
    if not normalized:
        raise ProjectPermissionError(400, t("project_permission.at_least_one_action_required"))
    return normalized


def parse_actions(actions_json: Optional[str]) -> list[str]:
    if not actions_json:
        return []
    try:
        value = json.loads(actions_json)
    except Exception:
        return []
    if not isinstance(value, list):
        return []
    return [action for action in value if action in PROJECT_PERMISSION_ACTIONS]


def _parse_role_actions(actions_json: Optional[str]) -> set[str]:
    if not actions_json:
        return set()
    try:
        value = json.loads(actions_json)
    except Exception:
        return set()
    if not isinstance(value, list):
        return set()
    return {a for a in value if a in PROJECT_PERMISSION_ACTIONS}


def role_allowed_actions(role: str, db: Optional[Session] = None) -> set[str]:
    """角色的动作上限(ceiling)。

    P1 可管理化:db 提供时优先查 Role 表 —— 自定义角色用其 actions_json;系统角色若有"覆盖"行也用之;
    is_admin 行返回全部 action。无对应(启用)行或未传 db 时回落硬编码 ROLE_ACTION_LIMITS,
    保证历史 5 个系统角色零种子即与改造前完全等价。"""
    if db is not None and role:
        row = db.query(Role).filter(Role.role_key == role, Role.status == "enabled").first()
        if row is not None:
            # 防御纵深:只有系统管理员键(superadmin/admin)的 is_admin 行才放全开,
            # 杜绝经迁移/直连 SQL 造出 is_admin=1 的自定义角色而逼近 admin 能力。
            if row.is_admin and role in _ADMIN_ROLE_KEYS:
                return set(PROJECT_PERMISSION_ACTIONS)
            return _parse_role_actions(row.actions_json)
    return set(ROLE_ACTION_LIMITS.get(role, set()))


def is_known_role(db: Session, role_key: str) -> bool:
    """role_key 是否为已知角色:硬编码 5 系统角色之一,或 Role 表中启用的(自定义)角色。"""
    if role_key in VALID_ROLES:
        return True
    return db.query(Role.id).filter(
        Role.role_key == role_key,
        Role.status == "enabled",
    ).first() is not None


def is_admin_scope(user: UserAccount) -> bool:
    return bool(user and user.role in {"superadmin", "admin"})


def get_role_data_scope(role_key: str, db: Optional[Session] = None) -> str:
    """角色的数据范围档。db 提供且 Role 行(启用)存在时取其 data_scope,否则默认 'custom'。
    P2 仅强制 'all'(全局:在动作上限内对所有资源放行,无需文件夹授权);'custom' 及任何尚未强制的档
    一律回落到文件夹授权(限制性安全默认)——确保任何取值都不会比 'custom' 授予更多。"""
    if db is not None and role_key:
        row = db.query(Role.data_scope).filter(
            Role.role_key == role_key, Role.status == "enabled",
        ).first()
        if row is not None and row[0]:
            return str(row[0])
    return "custom"


def has_global_data_scope(user: UserAccount, db: Optional[Session] = None) -> bool:
    """非管理员但角色 data_scope='all':在动作上限内对所有资源放行(无需文件夹授权)。
    管理员另走 is_admin_scope,不计入此处。"""
    if not user or is_admin_scope(user):
        return False
    return get_role_data_scope(user.role if user else "", db) == "all"


def _ensure_project(db: Session, project_id: int) -> ProjectSpace:
    project = db.query(ProjectSpace).filter(
        ProjectSpace.id == project_id,
        ProjectSpace.is_deleted == 0,
    ).first()
    if project is None:
        raise ProjectPermissionError(404, t("project_permission.project_not_found"))
    return project


def _ensure_folder(db: Session, project_id: int, folder_id: Optional[int]) -> Optional[ProjectFolder]:
    if folder_id is None:
        return None
    folder = db.query(ProjectFolder).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    if folder is None:
        raise ProjectPermissionError(404, t("project_permission.folder_not_found"))
    return folder


def _validate_subject(db: Session, subject_type: str, subject_id: str) -> None:
    if subject_type not in VALID_SUBJECT_TYPES:
        raise ProjectPermissionError(400, t("project_permission.invalid_subject_type"))
    if not str(subject_id or "").strip():
        raise ProjectPermissionError(400, t("project_permission.subject_id_empty"))
    if subject_type == "role" and not is_known_role(db, subject_id):
        raise ProjectPermissionError(400, t("project_permission.unknown_role", subject_id=subject_id))
    if subject_type == "user":
        try:
            user_id = int(subject_id)
        except Exception:
            raise ProjectPermissionError(400, t("project_permission.user_subject_must_be_user_id"))
        exists = db.query(UserAccount.id).filter(UserAccount.id == user_id).first()
        if exists is None:
            raise ProjectPermissionError(404, t("project_permission.user_not_found"))


def permission_to_item(row: ProjectFolderPermission) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "folder_id": row.folder_id,
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "actions": parse_actions(row.actions_json),
        "status": row.status,
        "remark": row.remark,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_folder_permissions(
    db: Session,
    *,
    project_id: int,
    folder_id: Optional[int] = None,
    include_project_scope: bool = True,
) -> list[ProjectFolderPermission]:
    _ensure_project(db, project_id)
    if folder_id is not None:
        _ensure_folder(db, project_id, folder_id)
    query = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.project_id == project_id,
        ProjectFolderPermission.is_deleted == 0,
    )
    if folder_id is not None:
        if include_project_scope:
            query = query.filter(or_(
                ProjectFolderPermission.folder_id == folder_id,
                ProjectFolderPermission.folder_id.is_(None),
            ))
        else:
            query = query.filter(ProjectFolderPermission.folder_id == folder_id)
    return query.order_by(
        ProjectFolderPermission.folder_id.asc(),
        ProjectFolderPermission.subject_type.asc(),
        ProjectFolderPermission.subject_id.asc(),
        ProjectFolderPermission.id.asc(),
    ).all()


def upsert_folder_permission(
    db: Session,
    *,
    project_id: int,
    folder_id: Optional[int],
    subject_type: str,
    subject_id: str,
    actions: Iterable[str],
    operator: str,
    remark: Optional[str] = None,
) -> ProjectFolderPermission:
    _ensure_project(db, project_id)
    _ensure_folder(db, project_id, folder_id)
    subject_id = str(subject_id)
    _validate_subject(db, subject_type, subject_id)
    normalized_actions = normalize_actions(actions)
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
        row.actions_json = json.dumps(normalized_actions, ensure_ascii=False)
        row.status = "enabled"
        row.remark = remark
        row.updated_by = operator
        row.updated_at = _now_bjt()
        return row
    row = ProjectFolderPermission(
        project_id=project_id,
        folder_id=folder_id,
        subject_type=subject_type,
        subject_id=subject_id,
        actions_json=json.dumps(normalized_actions, ensure_ascii=False),
        status="enabled",
        remark=remark,
        created_by=operator,
        updated_by=operator,
    )
    db.add(row)
    db.flush()
    return row


def update_folder_permission(
    db: Session,
    *,
    permission_id: int,
    actions: Iterable[str],
    operator: str,
    status: Optional[str] = None,
    remark: Optional[str] = None,
) -> ProjectFolderPermission:
    row = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.id == permission_id,
        ProjectFolderPermission.is_deleted == 0,
    ).first()
    if row is None:
        raise ProjectPermissionError(404, t("project_permission.folder_permission_not_found"))
    row.actions_json = json.dumps(normalize_actions(actions), ensure_ascii=False)
    if status is not None:
        if status not in {"enabled", "disabled"}:
            raise ProjectPermissionError(400, t("project_permission.invalid_status"))
        row.status = status
    row.remark = remark
    row.updated_by = operator
    row.updated_at = _now_bjt()
    return row


def delete_folder_permission(db: Session, *, permission_id: int, operator: str) -> ProjectFolderPermission:
    row = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.id == permission_id,
        ProjectFolderPermission.is_deleted == 0,
    ).first()
    if row is None:
        raise ProjectPermissionError(404, t("project_permission.folder_permission_not_found"))
    row.is_deleted = 1
    row.status = "disabled"
    row.updated_by = operator
    row.updated_at = _now_bjt()
    return row


def resolve_user_folder_actions(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    folder_id: Optional[int],
) -> set[str]:
    role_limit = role_allowed_actions(user.role if user else "", db)
    if not role_limit:
        return set()
    if is_admin_scope(user):
        return role_limit
    folder_ids = _folder_ancestor_ids(db, project_id, folder_id)
    query = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.project_id == project_id,
        ProjectFolderPermission.status == "enabled",
        ProjectFolderPermission.is_deleted == 0,
        or_(
            ProjectFolderPermission.folder_id.is_(None),
            ProjectFolderPermission.folder_id.in_(folder_ids) if folder_ids else ProjectFolderPermission.folder_id.is_(None),
        ),
        or_(
            ProjectFolderPermission.subject_type == "role",
            ProjectFolderPermission.subject_type == "user",
        ),
    )
    rows = query.all()
    granted: set[str] = set()
    user_id = str(user.id) if user and user.id is not None else ""
    user_role = user.role if user else ""
    for row in rows:
        if row.subject_type == "role" and row.subject_id != user_role:
            continue
        if row.subject_type == "user" and row.subject_id != user_id:
            continue
        granted.update(parse_actions(row.actions_json))
    effective = granted.intersection(role_limit)
    if has_global_data_scope(user, db):
        # data_scope='all':除"权威类"动作(approve)外,上限内动作对所有文件夹放行;
        # approve 不随数据范围下放,仍只来自上面的显式 folder 授权(已并入 effective)。
        effective = effective | (role_limit - _DATA_SCOPE_GLOBAL_EXCLUDED)
    return effective


def has_folder_permission(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    folder_id: Optional[int],
    action: str,
) -> bool:
    if action not in PROJECT_PERMISSION_ACTIONS:
        return False
    return action in resolve_user_folder_actions(
        db,
        user=user,
        project_id=project_id,
        folder_id=folder_id,
    )


def get_project_root_folder_id(db: Session, project_id: int) -> Optional[int]:
    row = db.query(ProjectFolder.id).filter(
        ProjectFolder.project_id == project_id,
        ProjectFolder.path == "/",
        ProjectFolder.is_deleted == 0,
    ).first()
    return int(row[0]) if row else None


def get_resource_folder_id(
    db: Session,
    *,
    project_id: int,
    resource_type: str,
    resource_id: int,
) -> Optional[int]:
    binding = db.query(ProjectResourceBinding.folder_id).filter(
        ProjectResourceBinding.project_id == project_id,
        ProjectResourceBinding.resource_type == resource_type,
        ProjectResourceBinding.resource_id == resource_id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    return int(binding[0]) if binding and binding[0] is not None else None


def has_resource_permission(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    resource_type: str,
    resource_id: int,
    action: str = "view",
) -> bool:
    if is_admin_scope(user):
        return action in role_allowed_actions(user.role if user else "", db)
    folder_id = get_resource_folder_id(
        db,
        project_id=project_id,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    if folder_id is not None:
        return has_folder_permission(
            db,
            user=user,
            project_id=project_id,
            folder_id=folder_id,
            action=action,
        )
    if has_folder_permission(
        db,
        user=user,
        project_id=project_id,
        folder_id=None,
        action=action,
    ):
        return True
    root_folder_id = get_project_root_folder_id(db, project_id)
    if root_folder_id is None:
        return False
    return has_folder_permission(
        db,
        user=user,
        project_id=project_id,
        folder_id=root_folder_id,
        action=action,
    )


def resolve_resource_actions(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    resource_type: str,
    resource_id: int,
) -> list[str]:
    return [
        action
        for action in PROJECT_PERMISSION_ACTIONS
        if has_resource_permission(
            db,
            user=user,
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
        )
    ]


def apply_table_config_resource_permission_filter(
    db: Session,
    query,
    *,
    user: UserAccount,
    project_id: Optional[int],
    action: str = "view",
):
    if is_admin_scope(user):
        return query
    clauses = _table_resource_permission_clauses(
        db,
        user=user,
        project_id=project_id,
        action=action,
    )
    if not clauses:
        return query.filter(false())
    return query.outerjoin(
        ProjectResourceBinding,
        and_(
            ProjectResourceBinding.project_id == TableConfig.project_id,
            ProjectResourceBinding.resource_type == "table_config",
            ProjectResourceBinding.resource_id == TableConfig.id,
            ProjectResourceBinding.is_deleted == 0,
        ),
    ).filter(or_(*clauses))


def apply_related_table_resource_permission_filter(
    db: Session,
    query,
    *,
    table_id_column,
    user: UserAccount,
    project_id: Optional[int],
    action: str = "view",
):
    if is_admin_scope(user):
        return query
    clauses = _table_resource_permission_clauses(
        db,
        user=user,
        project_id=project_id,
        action=action,
    )
    if not clauses:
        return query.filter(false())
    return query.join(
        TableConfig,
        TableConfig.id == table_id_column,
    ).outerjoin(
        ProjectResourceBinding,
        and_(
            ProjectResourceBinding.project_id == TableConfig.project_id,
            ProjectResourceBinding.resource_type == "table_config",
            ProjectResourceBinding.resource_id == TableConfig.id,
            ProjectResourceBinding.is_deleted == 0,
        ),
    ).filter(TableConfig.is_deleted == 0, or_(*clauses))


def apply_related_table_resource_any_permission_filter(
    db: Session,
    query,
    *,
    table_id_column,
    user: UserAccount,
    project_id: Optional[int],
    actions: Iterable[str],
):
    if is_admin_scope(user):
        return query
    clauses = []
    for action in actions:
        clauses.extend(_table_resource_permission_clauses(
            db,
            user=user,
            project_id=project_id,
            action=action,
        ))
    if not clauses:
        return query.filter(false())
    return query.join(
        TableConfig,
        TableConfig.id == table_id_column,
    ).outerjoin(
        ProjectResourceBinding,
        and_(
            ProjectResourceBinding.project_id == TableConfig.project_id,
            ProjectResourceBinding.resource_type == "table_config",
            ProjectResourceBinding.resource_id == TableConfig.id,
            ProjectResourceBinding.is_deleted == 0,
        ),
    ).filter(TableConfig.is_deleted == 0, or_(*clauses))


def _table_resource_permission_clauses(
    db: Session,
    *,
    user: UserAccount,
    project_id: Optional[int],
    action: str,
) -> list:
    project_ids = [project_id] if project_id else [
        row[0]
        for row in db.query(ProjectSpace.id).filter(ProjectSpace.is_deleted == 0).all()
    ]
    clauses = []
    for pid in project_ids:
        conditions = _table_resource_permission_conditions(
            db,
            user=user,
            project_id=pid,
            action=action,
        )
        if conditions:
            clauses.append(and_(TableConfig.project_id == pid, or_(*conditions)))
    return clauses


def _table_resource_permission_conditions(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    action: str,
) -> Optional[list]:
    permitted_folder_ids = list_permitted_folder_ids(
        db,
        user=user,
        project_id=project_id,
        action=action,
    )
    can_project_scope = has_folder_permission(
        db,
        user=user,
        project_id=project_id,
        folder_id=None,
        action=action,
    )
    root_folder_id = get_project_root_folder_id(db, project_id)
    include_unfoldered = can_project_scope or (
        root_folder_id is not None and root_folder_id in permitted_folder_ids
    )
    if not permitted_folder_ids and not include_unfoldered:
        return None
    conditions = []
    if permitted_folder_ids:
        conditions.append(ProjectResourceBinding.folder_id.in_(permitted_folder_ids))
    if include_unfoldered:
        conditions.append(ProjectResourceBinding.folder_id.is_(None))
    return conditions


def list_permitted_folder_ids(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
    action: str = "view",
) -> list[int]:
    if action not in PROJECT_PERMISSION_ACTIONS:
        return []
    folders = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).order_by(ProjectFolder.path.asc(), ProjectFolder.id.asc()).all()
    if is_admin_scope(user):
        return [folder.id for folder in folders]
    if action not in role_allowed_actions(user.role if user else "", db):
        return []
    if has_global_data_scope(user, db) and action not in _DATA_SCOPE_GLOBAL_EXCLUDED:
        return [folder.id for folder in folders]  # data_scope='all':非权威类动作在上限内即可见全部文件夹;approve 仍走显式授权
    rows = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.project_id == project_id,
        ProjectFolderPermission.status == "enabled",
        ProjectFolderPermission.is_deleted == 0,
        or_(
            ProjectFolderPermission.subject_type == "role",
            ProjectFolderPermission.subject_type == "user",
        ),
    ).all()
    user_id = str(user.id) if user and user.id is not None else ""
    user_role = user.role if user else ""
    granted_folder_ids: set[Optional[int]] = set()
    for row in rows:
        if row.subject_type == "role" and row.subject_id != user_role:
            continue
        if row.subject_type == "user" and row.subject_id != user_id:
            continue
        if action in parse_actions(row.actions_json):
            granted_folder_ids.add(row.folder_id)
    if None in granted_folder_ids:
        return [folder.id for folder in folders]
    by_id = {folder.id: folder for folder in folders}
    permitted: set[int] = set()
    for granted_id in granted_folder_ids:
        if granted_id not in by_id:
            continue
        granted_folder = by_id[granted_id]
        for folder in folders:
            if _is_same_or_descendant(folder, granted_folder):
                permitted.add(folder.id)
    return sorted(permitted)


def list_visible_folder_ids(
    db: Session,
    *,
    user: UserAccount,
    project_id: int,
) -> list[int]:
    """Folder ids the user can SEE at all in a project — i.e. holds ANY granted
    action on (intersected with their role ceiling), plus descendants of granted
    folders. Admins/superadmins see every folder. Unlike list_permitted_folder_ids
    (single action) this unions across all actions, so a filler granted only
    fill/submit (no view) is not wrongly hidden from the scope picker.
    """
    folders = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).order_by(ProjectFolder.path.asc(), ProjectFolder.id.asc()).all()
    if is_admin_scope(user):
        return [folder.id for folder in folders]
    ceiling = role_allowed_actions(user.role if user else "", db)
    if not ceiling:
        return []
    if has_global_data_scope(user, db):
        return [folder.id for folder in folders]  # data_scope='all':可见全部文件夹
    rows = db.query(ProjectFolderPermission).filter(
        ProjectFolderPermission.project_id == project_id,
        ProjectFolderPermission.status == "enabled",
        ProjectFolderPermission.is_deleted == 0,
    ).all()
    user_id = str(user.id) if user and user.id is not None else ""
    user_role = user.role if user else ""
    granted_folder_ids: set[Optional[int]] = set()
    for row in rows:
        if row.subject_type == "role" and row.subject_id != user_role:
            continue
        if row.subject_type == "user" and row.subject_id != user_id:
            continue
        if ceiling.intersection(parse_actions(row.actions_json)):
            granted_folder_ids.add(row.folder_id)
    if None in granted_folder_ids:  # project-wide grant
        return [folder.id for folder in folders]
    by_id = {folder.id: folder for folder in folders}
    permitted: set[int] = set()
    for granted_id in granted_folder_ids:
        granted_folder = by_id.get(granted_id)
        if granted_folder is None:
            continue
        for folder in folders:
            if _is_same_or_descendant(folder, granted_folder):
                permitted.add(folder.id)
    return sorted(permitted)


def _folder_ancestor_ids(db: Session, project_id: int, folder_id: Optional[int]) -> list[int]:
    if folder_id is None:
        return []
    result: list[int] = []
    seen: set[int] = set()
    current = db.query(ProjectFolder).filter(
        ProjectFolder.id == folder_id,
        ProjectFolder.project_id == project_id,
        ProjectFolder.is_deleted == 0,
    ).first()
    while current and current.id not in seen:
        seen.add(current.id)
        result.append(current.id)
        if current.parent_id is None:
            break
        current = db.query(ProjectFolder).filter(
            ProjectFolder.id == current.parent_id,
            ProjectFolder.project_id == project_id,
            ProjectFolder.is_deleted == 0,
        ).first()
    return result


def _is_same_or_descendant(folder: ProjectFolder, ancestor: ProjectFolder) -> bool:
    if folder.id == ancestor.id:
        return True
    if ancestor.path == "/":
        return True
    prefix = ancestor.path.rstrip("/") + "/"
    return bool(folder.path and folder.path.startswith(prefix))
