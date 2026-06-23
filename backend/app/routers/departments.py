"""Department (组织部门树) APIs — v6 审批管理 P1.

部门是组织级 master data(不绑 project),为审批人来源 / 任务下发 / OA 同步打底。
层级靠 parent_id,path 用不透明唯一串(便于子树查询 + 唯一约束),软删除连子部门。
写操作要求 admin(superadmin 自动放行);读对所有登录用户开放。
"""

from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Department, UserAccount, _now_bjt
from app.utils.audit import log_operation
from app.utils.auth import get_current_user, require_role
from app.i18n import t

router = APIRouter(prefix="/api/departments", tags=["组织管理"])


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


def _dept_to_item(dept: Department, leader_name: Optional[str] = None) -> dict:
    return {
        "id": dept.id,
        "parent_id": dept.parent_id,
        "dept_name": dept.dept_name,
        "dept_code": dept.dept_code,
        "path": dept.path,
        "leader_user_id": dept.leader_user_id,
        "leader_name": leader_name,
        "sort_no": dept.sort_no,
        "status": dept.status,
        "remark": dept.remark,
    }


def _get_department(db: Session, dept_id: int) -> Department:
    dept = db.query(Department).filter(
        Department.id == dept_id,
        Department.is_deleted == 0,
    ).first()
    if dept is None:
        raise HTTPException(404, t("department.not_found"))
    return dept


def _ensure_leader_exists(db: Session, user_id: int) -> None:
    exists = db.query(UserAccount.id).filter(
        UserAccount.id == user_id,
        UserAccount.status == "enabled",
    ).first()
    if exists is None:
        raise HTTPException(400, t("department.leader_not_found"))


def _leader_name(db: Session, user_id: Optional[int]) -> Optional[str]:
    if not user_id:
        return None
    u = db.query(UserAccount).filter(UserAccount.id == user_id).first()
    return (u.display_name or u.username) if u else None


def _leader_name_map(db: Session, rows: List[Department]) -> dict:
    ids = {d.leader_user_id for d in rows if d.leader_user_id}
    if not ids:
        return {}
    users = db.query(UserAccount).filter(UserAccount.id.in_(ids)).all()
    return {u.id: (u.display_name or u.username) for u in users}


class DepartmentCreateRequest(BaseModel):
    dept_name: str = Field(..., min_length=1, max_length=128)
    parent_id: Optional[int] = None
    dept_code: Optional[str] = Field(None, max_length=64)
    leader_user_id: Optional[int] = None
    remark: Optional[str] = Field(None, max_length=500)


class DepartmentUpdateRequest(BaseModel):
    dept_name: Optional[str] = Field(None, min_length=1, max_length=128)
    dept_code: Optional[str] = Field(None, max_length=64)
    leader_user_id: Optional[int] = None
    sort_no: Optional[int] = None
    status: Optional[str] = Field(None, pattern="^(enabled|disabled)$")
    remark: Optional[str] = Field(None, max_length=500)


class DepartmentMoveRequest(BaseModel):
    parent_id: Optional[int] = None  # null = 移到顶层


@router.get("")
def list_departments(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """组织部门全量列表(扁平,前端按 parent_id 自建树)。"""
    rows = db.query(Department).filter(
        Department.is_deleted == 0,
    ).order_by(Department.path.asc(), Department.sort_no.asc(), Department.id.asc()).all()
    names = _leader_name_map(db, rows)
    return {"items": [_dept_to_item(d, names.get(d.leader_user_id)) for d in rows]}


@router.post("")
def create_department(
    body: DepartmentCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """新建部门。path 用不透明唯一串,层级靠 parent_id。"""
    name = body.dept_name.strip()
    if not name:  # min_length=1 量的是 strip 前长度,纯空白会漏过 → 这里兜底
        raise HTTPException(400, t("department.name_required"))
    parent_id = body.parent_id or None  # 归一 0/falsy → None(与 move 一致,避免悬挂 parent)
    base_path = "/"
    if parent_id:
        parent = _get_department(db, parent_id)
        base_path = parent.path
    if body.leader_user_id is not None:
        _ensure_leader_exists(db, body.leader_user_id)
    dept = Department(
        parent_id=parent_id,
        dept_name=name,
        dept_code=((body.dept_code or "").strip() or None),
        path=f"{base_path}{uuid.uuid4().hex[:10]}/",
        leader_user_id=body.leader_user_id,
        sort_no=0,
        status="enabled",
        remark=body.remark,
        created_by=_username(user),
        updated_by=_username(user),
    )
    db.add(dept)
    db.flush()
    log_operation(db, "组织管理", "新建部门", "success", target_id=dept.id,
                  target_name=dept.dept_name, message=f"新建部门：{dept.dept_name}",
                  operator=_username(user))
    db.commit()
    db.refresh(dept)
    return _dept_to_item(dept, _leader_name(db, dept.leader_user_id))


@router.put("/{dept_id}")
def update_department(
    dept_id: int,
    body: DepartmentUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """改名 / 编码 / 负责人 / 排序 / 启停 / 备注。负责人可清空(显式传 null)。"""
    dept = _get_department(db, dept_id)
    if body.dept_name is not None:
        name = body.dept_name.strip()
        if not name:
            raise HTTPException(400, t("department.name_required"))
        dept.dept_name = name
    if body.dept_code is not None:
        dept.dept_code = body.dept_code.strip() or None
    if body.sort_no is not None:
        dept.sort_no = body.sort_no
    if body.status is not None:
        dept.status = body.status
    if body.remark is not None:
        dept.remark = body.remark
    # leader 允许清空(设为 null),故按"字段是否显式出现"判定,而非 is not None。
    if "leader_user_id" in body.model_fields_set:
        if body.leader_user_id is not None:
            _ensure_leader_exists(db, body.leader_user_id)
        dept.leader_user_id = body.leader_user_id
    dept.updated_by = _username(user)
    dept.updated_at = _now_bjt()
    log_operation(db, "组织管理", "更新部门", "success", target_id=dept.id,
                  target_name=dept.dept_name, message=f"更新部门：{dept.dept_name}",
                  operator=_username(user))
    db.commit()
    db.refresh(dept)
    return _dept_to_item(dept, _leader_name(db, dept.leader_user_id))


@router.post("/{dept_id}/move")
def move_department(
    dept_id: int,
    body: DepartmentMoveRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """改挂父级。重算自身 + 全部后代 path(子树整体平移),并防环。"""
    dept = _get_department(db, dept_id)
    old_path = dept.path
    if body.parent_id:
        parent = _get_department(db, body.parent_id)
        # 不能移到自身或自己的子树下(子树节点 path 以 old_path 为前缀)。
        if parent.id == dept.id or parent.path.startswith(old_path):
            raise HTTPException(400, t("department.cannot_move_into_self"))
        base_path = parent.path
        new_parent_id = parent.id
    else:
        base_path = "/"
        new_parent_id = None
    seg = old_path.rstrip("/").rsplit("/", 1)[-1]  # 本节点不透明段(uuid),平移时保持
    new_path = f"{base_path}{seg}/"
    if new_path == old_path:
        return _dept_to_item(dept, _leader_name(db, dept.leader_user_id))  # 没变
    # 子树 = 自身 + 后代(path LIKE old_path%;尾随 / 保证前缀不误伤同前缀兄弟)。
    subtree = db.query(Department).filter(
        Department.is_deleted == 0,
        Department.path.like(f"{old_path}%"),
    ).all()
    now = _now_bjt()
    for d in subtree:
        d.path = new_path + d.path[len(old_path):]
        d.updated_by = _username(user)
        d.updated_at = now
    dept.parent_id = new_parent_id  # dept 自身 path 已在上面循环里改好
    log_operation(db, "组织管理", "移动部门", "success", target_id=dept.id,
                  target_name=dept.dept_name,
                  message=f"移动部门：{dept.dept_name}(含子部门共 {len(subtree)} 个)",
                  operator=_username(user))
    db.commit()
    db.refresh(dept)
    return _dept_to_item(dept, _leader_name(db, dept.leader_user_id))


@router.delete("/{dept_id}")
def delete_department(
    dept_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """删除部门(连同子部门软删);其下成员的 department_id 置空。"""
    dept = _get_department(db, dept_id)
    subtree = db.query(Department).filter(
        Department.is_deleted == 0,
        Department.path.like(f"{dept.path}%"),
    ).all()
    ids = [d.id for d in subtree]
    now = _now_bjt()
    db.query(Department).filter(Department.id.in_(ids)).update(
        {Department.is_deleted: 1, Department.updated_by: _username(user), Department.updated_at: now},
        synchronize_session=False,
    )
    # 解绑成员:这些部门下的用户 department_id 置空(避免悬挂引用)。
    db.query(UserAccount).filter(UserAccount.department_id.in_(ids)).update(
        {UserAccount.department_id: None}, synchronize_session=False,
    )
    log_operation(db, "组织管理", "删除部门", "success", target_id=dept.id,
                  target_name=dept.dept_name,
                  message=f"删除部门：{dept.dept_name}(含子部门共 {len(ids)} 个)",
                  operator=_username(user))
    db.commit()
    return {"detail": "已删除", "deleted_department_count": len(ids)}
