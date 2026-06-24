"""Approval center read APIs — v6 审批管理 P2.3(我的待办 + 审批总览).

读模型,建在 P2.2 引擎(ApprovalInstance/ApprovalTask)之上。审批"动作"仍走现有
decide 端点(它们已收编进引擎),本路由只读:
- GET /api/approval/overview   : 按状态聚合计数(总览卡片;按可见性过滤)
- GET /api/approval/instances  : 审批实例列表(审批总览;按可见性过滤)
- GET /api/approval/my-tasks   : 当前用户可审的待办(actor_authorized + folder 'approve' 门,与 decide 一致)

可见性/可审与现有填报审批门一致(避免越权枚举与"列出来却 403"):admin 全见;
否则按业务对象(submission/batch)的 folder 权限/提交人本人过滤。
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ApprovalFlow, ApprovalInstance, ApprovalTask, FormSubmission, FormSubmissionBatch,
    ProjectForm, UserAccount,
)
from app.services import approval_engine
from app.services.project_permissions import has_folder_permission, is_admin_scope
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/approval", tags=["审批管理"])

_BIZ_LABEL = {"fill_writeback": "填报回写", "fill_revise": "填报修订",
              "ops_writeback": "运维回写", "generic": "通用审批"}


def _biz_meta(db: Session, inst: ApprovalInstance) -> dict:
    """一次查出业务对象(submission/batch)的 project_id/folder_id/提交人/表单名。"""
    project_id = folder_id = submitter = form_id = None
    if inst.biz_target_type == "submission":
        row = db.query(FormSubmission).filter(FormSubmission.id == inst.biz_target_id).first()
    elif inst.biz_target_type == "batch":
        row = db.query(FormSubmissionBatch).filter(FormSubmissionBatch.id == inst.biz_target_id).first()
    else:
        row = None
    if row is not None:
        project_id, folder_id, submitter, form_id = row.project_id, row.folder_id, row.submitter_user, row.form_id
    form_name = None
    if form_id is not None:
        form = db.query(ProjectForm).filter(ProjectForm.id == form_id).first()
        form_name = form.form_name if form is not None else None
    return {"project_id": project_id, "folder_id": folder_id, "submitter_user": submitter,
            "form_id": form_id, "form_name": form_name}


def _can_act(db: Session, user: UserAccount, inst: ApprovalInstance, meta: dict, node: Optional[dict] = None) -> bool:
    """是否能真正审这条(与 decide_* 鉴权一致):配置的具名节点用 actor_authorized;
    默认/folder_approve 节点用 folder 'approve' 门。node = 该待办所在图节点(graph)。"""
    if is_admin_scope(user):
        return True
    if not approval_engine.is_default_gate_node(inst, node=node):
        return approval_engine.actor_authorized(db, instance=inst, user=user, node=node)
    if meta["project_id"] is None:
        return False
    return has_folder_permission(db, user=user, project_id=meta["project_id"],
                                 folder_id=meta["folder_id"], action="approve")


def _can_see(db: Session, user: UserAccount, meta: dict) -> bool:
    """可见性(总览/列表):admin、提交人本人、或对该范围有 approve/writeback/manage_form 权限。"""
    if is_admin_scope(user):
        return True
    if meta["project_id"] is None:
        return False
    if meta["submitter_user"] and meta["submitter_user"] == (user.username or ""):
        return True
    return any(has_folder_permission(db, user=user, project_id=meta["project_id"],
                                     folder_id=meta["folder_id"], action=a)
               for a in ("approve", "writeback", "manage_form"))


def _flow_name(db: Session, flow_id: Optional[int]) -> Optional[str]:
    if not flow_id:
        return None
    f = db.query(ApprovalFlow).filter(ApprovalFlow.id == flow_id).first()
    return f.flow_name if f is not None else None


def _instance_item(db: Session, inst: ApprovalInstance, meta: dict) -> dict:
    return {
        "id": inst.id,
        "biz_type": inst.biz_type,
        "biz_type_label": _BIZ_LABEL.get(inst.biz_type, inst.biz_type),
        "biz_target_type": inst.biz_target_type,
        "biz_target_id": inst.biz_target_id,
        "status": inst.status,
        "current_seq": inst.current_seq,
        "total_nodes": inst.total_nodes,
        "flow_id": inst.flow_id,
        "flow_name": _flow_name(db, inst.flow_id) or ("默认单节点" if inst.flow_id is None else None),
        "initiator_user": inst.initiator_user,
        "project_id": inst.project_id,
        "form_name": meta["form_name"],
        "submitter_user": meta["submitter_user"],
        "started_at": inst.created_at.strftime("%Y-%m-%d %H:%M") if inst.created_at else None,
        "finished_at": inst.finished_at.strftime("%Y-%m-%d %H:%M") if inst.finished_at else None,
    }


@router.get("/overview")
def approval_overview(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """按状态聚合计数(只统计当前用户可见的实例)。"""
    counts = {"running": 0, "approved": 0, "returned": 0, "rejected": 0}
    rows = db.query(ApprovalInstance).filter(ApprovalInstance.is_deleted == 0).all()
    for inst in rows:
        if not _can_see(db, user, _biz_meta(db, inst)):
            continue
        if inst.status in counts:
            counts[inst.status] += 1
    return {**counts, "total": sum(counts.values())}


@router.get("/instances")
def list_approval_instances(
    status: Optional[str] = None,
    biz_type: Optional[str] = None,
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """审批实例列表(审批总览),按可见性过滤。"""
    q = db.query(ApprovalInstance).filter(ApprovalInstance.is_deleted == 0)
    if status:
        q = q.filter(ApprovalInstance.status == status)
    if biz_type:
        q = q.filter(ApprovalInstance.biz_type == biz_type)
    rows = q.order_by(ApprovalInstance.id.desc()).all()
    items = []
    for inst in rows:
        meta = _biz_meta(db, inst)
        if not _can_see(db, user, meta):
            continue
        items.append(_instance_item(db, inst, meta))
        if len(items) >= limit:
            break
    return {"items": items}


@router.get("/my-tasks")
def my_approval_tasks(
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """当前用户可审的待办:running 实例的当前 pending 节点,且 actor_authorized 通过、
    且对该范围有 folder 'approve' 能力(与 decide 一致,避免列出来却 403)。"""
    instances = db.query(ApprovalInstance).filter(
        ApprovalInstance.status == "running",
        ApprovalInstance.is_deleted == 0,
    ).order_by(ApprovalInstance.id.desc()).all()
    items = []
    for inst in instances:
        graph = inst.runtime_json is not None
        q = db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == inst.id,
            ApprovalTask.status == "pending",
            ApprovalTask.is_deleted == 0,
            or_(ApprovalTask.assignee_user_id == user.id, ApprovalTask.assignee_user_id.is_(None)),
        )
        if graph:
            active = approval_engine.active_node_keys(inst)
            if not active:
                continue
            q = q.filter(ApprovalTask.node_key.in_(active))
        else:
            q = q.filter(ApprovalTask.seq == inst.current_seq)
        # 并行时同一实例可有多条候选(多活动分支):逐条找 user 真正能审的那条,
        # 否则 first() 永远取排序最前的分支 → 非首分支的审批人看不到自己的待办。
        meta = _biz_meta(db, inst)
        chosen = None
        for task in q.order_by(ApprovalTask.id.asc()).all():
            node = approval_engine.node_by_key(inst, task.node_key) if graph else None
            if not approval_engine.actor_authorized(db, instance=inst, user=user, node=node):
                continue
            if not _can_act(db, user, inst, meta, node):
                continue
            chosen = task
            break
        if chosen is None:
            continue
        item = _instance_item(db, inst, meta)
        item["task_id"] = chosen.id
        item["node_name"] = chosen.node_name
        item["node_seq"] = chosen.seq
        item["node_key"] = chosen.node_key
        items.append(item)
    return {"items": items}
