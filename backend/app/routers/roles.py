"""角色管理(P1 角色可管理化)。

设计要点(与既有 folder-scope / 审批 / capability 协调,最小改动):
- 5 个历史系统角色(superadmin/admin/operator/filler/viewer)始终存在,由硬编码 ROLE_ACTION_LIMITS 合成;
  为系统角色建 Role 行 = 对其动作上限做"覆盖"(project_permissions.role_allowed_actions db-first 生效)。
- 自定义角色写入 Role 表,role_key 必须是新 slug;is_admin 恒为 0(管理员域仅限两个系统角色,避免提权面)。
- 角色的 action 集合即权限上限(ceiling),与 folder 授权求交后才是有效权限;鉴权权威仍在后端既有链路。
- 删除自定义角色前校验未被任何用户/文件夹授权引用,防悬挂。
"""
from __future__ import annotations

import json
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Role, UserAccount, ProjectFolderPermission, FieldConfig, ApprovalFlowNode, _now_bjt,
)
from app.utils.auth import get_current_user, require_role
from app.utils.audit import log_operation
from app.services.project_permissions import (
    PROJECT_PERMISSION_ACTIONS,
    ROLE_ACTION_LIMITS,
    VALID_ROLES as SYSTEM_ROLE_KEYS,
)
from app.i18n import t

router = APIRouter(prefix="/api/roles", tags=["角色管理"])

# 系统角色显示名(中文优先,与部门/审批等模块一致)
_SYSTEM_ROLE_NAMES = {
    "superadmin": "超级管理员",
    "admin": "管理员",
    "operator": "操作员",
    "filler": "填报员",
    "viewer": "查看者",
}
_ADMIN_SCOPE_KEYS = {"superadmin", "admin"}

# action 词表(权限点)+ 中文标签,供前端构建勾选树
_ACTION_LABELS = {
    "view": "查看",
    "export": "导出",
    "import": "导入",
    "edit": "编辑",
    "writeback": "回写",
    "rollback": "版本回退",
    "restore_scene": "场景恢复",
    "manage_memory": "项目记忆",
    "manage_permission": "权限管理",
    "fill": "填报",
    "submit": "提交",
    "approve": "审批",
    "manage_form": "表单管理",
}

_ROLE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


# ── Schemas ──

class RoleOut(BaseModel):
    role_key: str
    name: str
    is_admin: bool
    is_system: bool
    status: str
    data_scope: str
    actions: List[str]
    user_count: int = 0
    remark: Optional[str] = None


class RoleCreate(BaseModel):
    role_key: str
    name: str
    actions: List[str] = []
    data_scope: str = "custom"
    remark: Optional[str] = None


class RoleUpdate(BaseModel):
    name: Optional[str] = None
    actions: Optional[List[str]] = None
    data_scope: Optional[str] = None
    status: Optional[str] = None
    remark: Optional[str] = None


_VALID_DATA_SCOPES = {"all", "dept", "dept_and_child", "self", "custom"}


def _normalize_actions(actions: List[str]) -> List[str]:
    seen: List[str] = []
    for a in actions or []:
        a = str(a or "").strip()
        if a and a in PROJECT_PERMISSION_ACTIONS and a not in seen:
            seen.append(a)
    return seen


def _user_counts(db: Session) -> dict[str, int]:
    from sqlalchemy import func
    rows = db.query(UserAccount.role, func.count(UserAccount.id)).group_by(UserAccount.role).all()
    return {r[0]: r[1] for r in rows if r[0]}


def _override_row(db: Session, role_key: str) -> Optional[Role]:
    """系统角色的"覆盖"行;仅启用行视为有效(与 role_allowed_actions 的 enabled-only 语义一致,
    避免 list 展示与实际鉴权背离)。"""
    return db.query(Role).filter(Role.role_key == role_key, Role.status == "enabled").first()


def _role_referenced(db: Session, role_key: str) -> bool:
    """role_key 是否被任何地方引用(用于删除前防悬挂/防同名重建静默改绑)。
    覆盖:用户主角色、文件夹授权(role 主体)、字段级 editable_roles CSV、审批节点 role 来源。"""
    if db.query(UserAccount.id).filter(UserAccount.role == role_key).first() is not None:
        return True
    if db.query(ProjectFolderPermission.id).filter(
        ProjectFolderPermission.subject_type == "role",
        ProjectFolderPermission.subject_id == role_key,
        ProjectFolderPermission.is_deleted == 0,
    ).first() is not None:
        return True
    # FieldConfig.editable_roles 是逗号串,按精确成员判定(避免子串误判)
    for (csv,) in db.query(FieldConfig.editable_roles).filter(
        FieldConfig.editable_roles.isnot(None), FieldConfig.editable_roles != "",
    ).all():
        if role_key in [s.strip() for s in str(csv).split(",") if s.strip()]:
            return True
    # 审批节点 approver_source=='role' 的 approver_value_json(JSON 角色名数组)
    for (val,) in db.query(ApprovalFlowNode.approver_value_json).filter(
        ApprovalFlowNode.approver_source == "role",
        ApprovalFlowNode.approver_value_json.isnot(None),
    ).all():
        try:
            arr = json.loads(val)
        except Exception:
            continue
        if isinstance(arr, list) and role_key in [str(x) for x in arr]:
            return True
    return False


def _system_role_out(role_key: str, override: Optional[Role], counts: dict[str, int]) -> RoleOut:
    is_admin = role_key in _ADMIN_SCOPE_KEYS
    if is_admin:
        actions = list(PROJECT_PERMISSION_ACTIONS)
    elif override is not None and override.actions_json:
        try:
            actions = [a for a in json.loads(override.actions_json) if a in PROJECT_PERMISSION_ACTIONS]
        except Exception:
            actions = sorted(ROLE_ACTION_LIMITS.get(role_key, set()))
    else:
        actions = sorted(ROLE_ACTION_LIMITS.get(role_key, set()))
    return RoleOut(
        role_key=role_key,
        name=(override.name if override and override.name else _SYSTEM_ROLE_NAMES.get(role_key, role_key)),
        is_admin=is_admin,
        is_system=True,
        status=(override.status if override else "enabled"),
        data_scope=(override.data_scope if override else ("all" if is_admin else "custom")),
        actions=actions,
        user_count=counts.get(role_key, 0),
        remark=(override.remark if override else None),
    )


# ── Endpoints ──

@router.get("/actions")
def list_actions(user: UserAccount = Depends(require_role("admin"))):
    """权限点词表(供前端勾选树)。"""
    return [{"action": a, "label": _ACTION_LABELS.get(a, a)} for a in PROJECT_PERMISSION_ACTIONS]


@router.get("", response_model=List[RoleOut])
def list_roles(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    counts = _user_counts(db)
    result: List[RoleOut] = []
    # 系统角色(合成 + 可能的覆盖行),保持稳定顺序
    for key in ("superadmin", "admin", "operator", "filler", "viewer"):
        result.append(_system_role_out(key, _override_row(db, key), counts))
    # 自定义角色(role 表中 role_key 不在系统 5 内)
    rows = db.query(Role).filter(Role.role_key.notin_(SYSTEM_ROLE_KEYS)).order_by(Role.id).all()
    for r in rows:
        try:
            actions = [a for a in json.loads(r.actions_json or "[]") if a in PROJECT_PERMISSION_ACTIONS]
        except Exception:
            actions = []
        result.append(RoleOut(
            role_key=r.role_key, name=r.name, is_admin=bool(r.is_admin), is_system=bool(r.is_system),
            status=r.status, data_scope=r.data_scope, actions=actions,
            user_count=counts.get(r.role_key, 0), remark=r.remark,
        ))
    return result


@router.post("", response_model=RoleOut)
def create_role(
    body: RoleCreate,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    key = (body.role_key or "").strip()
    if not _ROLE_KEY_RE.match(key):
        raise HTTPException(400, t("role.key_invalid"))
    if key in SYSTEM_ROLE_KEYS:
        raise HTTPException(409, t("role.key_is_system"))
    if db.query(Role.id).filter(Role.role_key == key).first():
        raise HTTPException(409, t("role.key_exists"))
    if body.data_scope not in _VALID_DATA_SCOPES:
        raise HTTPException(400, t("role.data_scope_invalid"))
    if not (body.name or "").strip():
        raise HTTPException(400, t("role.name_required"))
    row = Role(
        role_key=key,
        name=body.name.strip(),
        is_admin=0,  # 自定义角色一律非管理员域,避免提权面
        is_system=0,
        data_scope=body.data_scope,
        status="enabled",
        actions_json=json.dumps(_normalize_actions(body.actions), ensure_ascii=False),
        remark=body.remark,
    )
    db.add(row)
    db.flush()
    log_operation(db, "角色管理", "新增角色", "success", target_name=key,
                  message=f"新增自定义角色 {key}（{row.name}）", operator=user.username)
    db.commit()
    db.refresh(row)
    return RoleOut(role_key=row.role_key, name=row.name, is_admin=False, is_system=False,
                   status=row.status, data_scope=row.data_scope,
                   actions=_normalize_actions(body.actions), user_count=0, remark=row.remark)


@router.put("/{role_key}", response_model=RoleOut)
def update_role(
    role_key: str,
    body: RoleUpdate,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    is_system = role_key in SYSTEM_ROLE_KEYS
    # 管理员域系统角色(superadmin/admin)的能力固定,不允许改(避免误降权/提权面)
    if role_key in _ADMIN_SCOPE_KEYS:
        raise HTTPException(400, t("role.cannot_modify_admin_role"))
    # 改系统角色(operator/filler/viewer)的动作上限 = 需要超管;其它(自定义)admin 即可
    if is_system and user.role != "superadmin":
        raise HTTPException(403, t("role.system_override_needs_superadmin"))

    row = _override_row(db, role_key)
    if row is None:
        if not is_system:
            raise HTTPException(404, t("role.not_found"))
        # 为系统角色首次建"覆盖"行,初值取硬编码上限
        row = Role(role_key=role_key, name=_SYSTEM_ROLE_NAMES.get(role_key, role_key),
                   is_admin=0, is_system=1, data_scope="custom", status="enabled",
                   actions_json=json.dumps(sorted(ROLE_ACTION_LIMITS.get(role_key, set())), ensure_ascii=False))
        db.add(row)

    if body.name is not None and body.name.strip():
        row.name = body.name.strip()
    if body.actions is not None:
        row.actions_json = json.dumps(_normalize_actions(body.actions), ensure_ascii=False)
    if body.data_scope is not None:
        if body.data_scope not in _VALID_DATA_SCOPES:
            raise HTTPException(400, t("role.data_scope_invalid"))
        row.data_scope = body.data_scope
    if body.status is not None:
        if body.status not in ("enabled", "disabled"):
            raise HTTPException(400, t("role.status_invalid"))
        if is_system and body.status == "disabled":
            raise HTTPException(400, t("role.system_cannot_disable"))
        row.status = body.status
    if body.remark is not None:
        row.remark = body.remark
    row.updated_at = _now_bjt()
    log_operation(db, "角色管理", "编辑角色", "success", target_name=role_key,
                  message=f"编辑角色 {role_key}", operator=user.username)
    db.commit()
    db.refresh(row)
    counts = _user_counts(db)
    if is_system:
        return _system_role_out(role_key, row, counts)
    try:
        actions = [a for a in json.loads(row.actions_json or "[]") if a in PROJECT_PERMISSION_ACTIONS]
    except Exception:
        actions = []
    return RoleOut(role_key=row.role_key, name=row.name, is_admin=bool(row.is_admin), is_system=False,
                   status=row.status, data_scope=row.data_scope, actions=actions,
                   user_count=counts.get(role_key, 0), remark=row.remark)


@router.delete("/{role_key}")
def delete_role(
    role_key: str,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    if role_key in SYSTEM_ROLE_KEYS:
        raise HTTPException(400, t("role.system_cannot_delete"))
    row = db.query(Role).filter(Role.role_key == role_key).first()
    if row is None:
        raise HTTPException(404, t("role.not_found"))
    # 引用校验:被用户主角色 / 文件夹授权 / 字段级 editable_roles / 审批节点引用则不可删,防悬挂与同名重建静默改绑
    if _role_referenced(db, role_key):
        raise HTTPException(409, t("role.in_use"))
    db.delete(row)
    log_operation(db, "角色管理", "删除角色", "success", target_name=role_key,
                  message=f"删除自定义角色 {role_key}", operator=user.username)
    db.commit()
    return {"detail": t("role.deleted")}
