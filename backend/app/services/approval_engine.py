"""Approval-flow runtime engine (v6 审批管理 P2.2).

A data-driven, multi-node *sequential* approval engine that SUBSUMES the existing
fill approval. decide_fill_approval / decide_batch_approval delegate their state
DECISION here; the engine decides whether an action is TERMINAL (final node, or
return/reject) or INTERMEDIATE (advance to the next node). The callers still mirror
the legacy FormSubmission/Batch.status on a terminal decision, so the verified
writeback chain (which reads status=='approved') keeps firing unchanged.

When no ApprovalFlow is configured for a biz_type, a built-in single-node default is
used → behaviour is byte-identical to the pre-engine single-step approve/return/reject.

P2.2 limitations (recorded — see [[project-v6-approval-management]]):
- Per-node approver IDENTITY is enforced ADDITIVELY (actor_authorized) ON TOP of the existing
  folder 'approve' gate — a configured node's designated approver must ALSO hold folder
  'approve' (or be admin). Relaxing the folder requirement for matched approvers is a later step.
- multi_mode='all'(会签) degrades to 'any': exactly one task is opened per node and the
  first action decides the node; reject_strategy is stored but not applied.
- direct submit_mode auto-approve does NOT create an instance (deliberate no-review bypass).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    ApprovalFlow,
    ApprovalFlowNode,
    ApprovalInstance,
    ApprovalTask,
    Department,
    UserAccount,
    _now_bjt,
)
from app.services.project_permissions import is_admin_scope

# 内置默认单节点流:审批人=现有 folder 'approve' 能力(沿用原门禁),一步即终态。
DEFAULT_NODE = {
    "node_name": "审批",
    "approver_source": "folder_approve",
    "approver_value": [],
    "multi_mode": "any",
    "reject_strategy": "to_initiator",
}

_TASK_STATUS_FOR_ACTION = {"approve": "approved", "return": "returned", "reject": "rejected"}


@dataclass
class EngineResult:
    terminal: bool
    decision: str            # approve / return / reject(terminal 时映射 _FILL_APPROVAL_DECISION)
    instance_status: str     # running / approved / returned / rejected
    next_seq: Optional[int] = None


def _node_dict(n: ApprovalFlowNode) -> dict:
    try:
        value = json.loads(n.approver_value_json) if n.approver_value_json else []
    except (ValueError, TypeError):
        value = []
    return {
        "node_name": n.node_name,
        "approver_source": n.approver_source,
        "approver_value": value if isinstance(value, list) else [],
        "multi_mode": n.multi_mode,
        "reject_strategy": n.reject_strategy,
    }


def resolve_flow(db: Session, *, biz_type: str, scope_form_id: Optional[int] = None,
                 scope_dept_id: Optional[int] = None) -> tuple[Optional[int], list[dict]]:
    """解析适用流程的节点。优先级:scoped(form) > scoped(dept) > is_default(global) > 内置单节点。
    返回 (flow_id 或 None, nodes[])。flow 无节点时也兜底为内置单节点。"""
    flows = db.query(ApprovalFlow).filter(
        ApprovalFlow.biz_type == biz_type,
        ApprovalFlow.status == "enabled",
        ApprovalFlow.is_deleted == 0,
    ).order_by(ApprovalFlow.id.asc()).all()
    chosen = None
    if scope_form_id is not None:
        chosen = next((f for f in flows if f.scope_type == "form" and f.scope_id == scope_form_id), None)
    if chosen is None and scope_dept_id is not None:
        chosen = next((f for f in flows if f.scope_type == "dept" and f.scope_id == scope_dept_id), None)
    if chosen is None:
        # 正常下 P2.1 已保证同 biz_type 至多一个 is_default;若 DB 直改并存,取最新(id 最大)确定性兜底。
        defaults = [f for f in flows if f.is_default == 1]
        chosen = defaults[-1] if defaults else None
    if chosen is None:
        return None, [dict(DEFAULT_NODE)]
    nodes = db.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == chosen.id,
        ApprovalFlowNode.is_deleted == 0,
    ).order_by(ApprovalFlowNode.seq.asc(), ApprovalFlowNode.id.asc()).all()
    if not nodes:
        return None, [dict(DEFAULT_NODE)]
    return chosen.id, [_node_dict(n) for n in nodes]


def _current_node(instance: ApprovalInstance) -> Optional[dict]:
    nodes = json.loads(instance.nodes_json) if instance.nodes_json else []
    if 0 <= instance.current_seq < len(nodes):
        return nodes[instance.current_seq]
    return None


def _dept_leader_user_ids(db: Session, instance: ApprovalInstance, value: list) -> set:
    """dept_leader 节点的合法审批人 = 指定部门(approver_value)或【发起人所在部门】的负责人 user_id。"""
    dept_ids = [int(v) for v in value if str(v).isdigit()] if value else []
    if not dept_ids:
        initiator = db.query(UserAccount).filter(
            UserAccount.username == instance.initiator_user).first()
        if initiator is not None and initiator.department_id:
            dept_ids = [initiator.department_id]
    if not dept_ids:
        return set()
    rows = db.query(Department).filter(
        Department.id.in_(dept_ids), Department.is_deleted == 0).all()
    return {d.leader_user_id for d in rows if d.leader_user_id}


def actor_authorized(db: Session, *, instance: ApprovalInstance, user: UserAccount) -> bool:
    """配置流的 per-node 审批人身份校验(追加式,在调用方的 folder 'approve' 门之上)。
    folder_approve / 无节点 → True(由 folder 门兜底);admin/superadmin 旁路(与 folder 权限一致)。
    role: 用户角色 ∈ approver_value;specified_user: 用户 id ∈ approver_value;
    initiator: 用户即发起人;dept_leader: 用户是发起人(或指定)部门的负责人。"""
    node = _current_node(instance)
    if node is None:
        return True
    src = node.get("approver_source")
    if src in (None, "folder_approve"):
        return True
    if is_admin_scope(user):
        return True
    value = node.get("approver_value") or []
    if src == "role":
        return user.role in value
    if src == "specified_user":
        return str(user.id) in [str(v) for v in value]
    if src == "initiator":
        return (user.username or "") == (instance.initiator_user or "")
    if src == "dept_leader":
        return user.id in _dept_leader_user_ids(db, instance, value)
    return False


def _live_instance(db: Session, target_type: str, target_id: int) -> Optional[ApprovalInstance]:
    return db.query(ApprovalInstance).filter(
        ApprovalInstance.biz_target_type == target_type,
        ApprovalInstance.biz_target_id == target_id,
        ApprovalInstance.status == "running",
        ApprovalInstance.is_deleted == 0,
    ).order_by(ApprovalInstance.id.desc()).first()


def _open_task(db: Session, instance: ApprovalInstance, seq: int, node: dict, operator: str) -> ApprovalTask:
    task = ApprovalTask(
        instance_id=instance.id, project_id=instance.project_id, seq=seq,
        node_name=node.get("node_name"), approver_source=node.get("approver_source"),
        approver_value_json=json.dumps(node.get("approver_value") or [], ensure_ascii=False),
        status="pending", created_by=operator, updated_by=operator,
    )
    db.add(task)
    db.flush()
    return task


def _current_task(db: Session, instance: ApprovalInstance) -> Optional[ApprovalTask]:
    return db.query(ApprovalTask).filter(
        ApprovalTask.instance_id == instance.id,
        ApprovalTask.seq == instance.current_seq,
        ApprovalTask.status == "pending",
        ApprovalTask.is_deleted == 0,
    ).order_by(ApprovalTask.id.asc()).first()


def start_instance(db: Session, *, biz_type: str, target_type: str, target_id: int,
                   project_id: int, initiator: str, scope_form_id: Optional[int] = None,
                   scope_dept_id: Optional[int] = None) -> ApprovalInstance:
    flow_id, nodes = resolve_flow(db, biz_type=biz_type, scope_form_id=scope_form_id, scope_dept_id=scope_dept_id)
    op = initiator or "system"
    inst = ApprovalInstance(
        flow_id=flow_id, biz_type=biz_type, biz_target_type=target_type, biz_target_id=target_id,
        project_id=project_id, status="running", current_seq=0, total_nodes=len(nodes),
        initiator_user=initiator, nodes_json=json.dumps(nodes, ensure_ascii=False),
        created_by=op, updated_by=op,
    )
    db.add(inst)
    db.flush()
    _open_task(db, inst, 0, nodes[0], op)
    return inst


def get_or_start_instance(db: Session, *, biz_type: str, target_type: str, target_id: int,
                          project_id: int, initiator: str, scope_form_id: Optional[int] = None,
                          scope_dept_id: Optional[int] = None) -> ApprovalInstance:
    inst = _live_instance(db, target_type, target_id)
    if inst is not None:
        return inst
    return start_instance(
        db, biz_type=biz_type, target_type=target_type, target_id=target_id,
        project_id=project_id, initiator=initiator,
        scope_form_id=scope_form_id, scope_dept_id=scope_dept_id,
    )


def advance(db: Session, *, instance: ApprovalInstance, action: str, actor: str,
            comment: Optional[str] = None) -> EngineResult:
    """记录当前节点决策并推进。approve 且非末节点 → 推进到下一节点(非终态,业务对象保持待审);
    approve 末节点 → 终态 approved;return/reject → 终态。

    契约:本函数**不 db.flush()** —— 实例/任务的状态变更留给调用方在提交前自行 flush
    (现有 decide_fill_approval / decide_batch_approval 两分支均已 flush;直接调用方在后续
    依赖这些变更的 SQL 读取前也必须先 flush)。已终态实例(status≠running)幂等返回、不再改写。"""
    if instance.status != "running":
        return EngineResult(terminal=True, decision=action, instance_status=instance.status)
    now = _now_bjt()
    task = _current_task(db, instance)
    if task is not None:
        task.status = _TASK_STATUS_FOR_ACTION.get(action, "approved")
        task.actor_user = actor
        task.action = action
        task.comment = comment
        task.acted_at = now
        task.updated_by = actor
    if action in ("return", "reject"):
        instance.status = "returned" if action == "return" else "rejected"
        instance.finished_at = now
        instance.updated_by = actor
        return EngineResult(terminal=True, decision=action, instance_status=instance.status)
    # approve
    next_seq = instance.current_seq + 1
    if next_seq >= instance.total_nodes:
        instance.status = "approved"
        instance.finished_at = now
        instance.updated_by = actor
        return EngineResult(terminal=True, decision="approve", instance_status="approved")
    # 还有后续节点:推进并开下一节点的待办,实例保持 running
    instance.current_seq = next_seq
    instance.updated_by = actor
    nodes = json.loads(instance.nodes_json) if instance.nodes_json else []
    next_node = nodes[next_seq] if next_seq < len(nodes) else dict(DEFAULT_NODE)
    _open_task(db, instance, next_seq, next_node, actor)
    return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=next_seq)
