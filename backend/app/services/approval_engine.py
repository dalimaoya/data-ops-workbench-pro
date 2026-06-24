"""Approval-flow runtime engine (v6 审批管理).

A data-driven approval engine that SUBSUMES the existing fill approval. decide_fill_approval /
decide_batch_approval delegate their state DECISION here; the engine decides whether an action is
TERMINAL (instance approved / returned / rejected) or INTERMEDIATE. The callers still mirror
FormSubmission/Batch.status on a terminal approve, so the verified writeback chain
(which reads status=='approved') keeps firing unchanged.

Two execution paths, picked per-instance:
- GRAPH mode (runtime_json present): a token/marking walk over a frozen node+edge graph. Supports
  linear (implicit sequential edges), 会签(multi_mode='all', one task per approver), conditional
  routing (condition nodes pick an out-edge by a closed-enum predicate, fails-closed), and parallel
  fork/join (multi active nodes + join synchronization by distinct predecessor). New instances are
  always graph mode; a flow with no configured edges gets implicit n0→n1→…→__end__ edges so it
  walks identically to the old linear engine. The built-in single node stays byte-identical.
- LEGACY mode (runtime_json IS NULL): the pre-graph linear current_seq body, verbatim — only for
  instances seeded without runtime (pre-upgrade in-flight rows / bare unit-test fixtures).

TERMINAL-APPROVE GATE (load-bearing): instance is 'approved' iff after consuming a node's out-edges
the marking has NO active approval node AND no partially-arrived join (every token drained to an end
sink). A premature approve would mirror status=approved and run writeback on half-approved data.
return/reject at any active node terminates the WHOLE instance (single submission has one status).
Per-node approver IDENTITY: configured named nodes use actor_authorized; default/folder_approve
nodes use the folder 'approve' gate (is_default_gate_node).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    ApprovalFlow,
    ApprovalFlowEdge,
    ApprovalFlowNode,
    ApprovalInstance,
    ApprovalTask,
    Department,
    FormSubmission,
    UserAccount,
    _now_bjt,
)
from app.services.project_permissions import is_admin_scope

# 内置默认单节点流:审批人=现有 folder 'approve' 能力(沿用原门禁),一步即终态。
DEFAULT_NODE = {
    "node_key": "n0", "node_type": "approval", "seq": 0,
    "node_name": "审批", "approver_source": "folder_approve",
    "approver_value": [], "multi_mode": "any", "reject_strategy": "to_initiator",
}
_END_KEY = "__end__"

_TASK_STATUS_FOR_ACTION = {"approve": "approved", "return": "returned", "reject": "rejected"}


@dataclass
class EngineResult:
    terminal: bool
    decision: str            # approve / return / reject
    instance_status: str     # running / approved / returned / rejected
    next_seq: Optional[int] = None


# ───────────────────────── condition eval (closed enum, fails-closed) ─────────────────────────

def _cmp(val, op: str, target) -> bool:
    try:
        if op == "eq":
            return str(val) == str(target)
        if op == "ne":
            return str(val) != str(target)
        if op in ("gt", "gte", "lt", "lte"):
            a, b = float(val), float(target)
            return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
        if op == "in":
            return str(val) in [str(x) for x in (target or [])]
        if op == "nin":
            return str(val) not in [str(x) for x in (target or [])]
    except (ValueError, TypeError):
        return False
    return False


def _eval_condition(cond: dict, context_json: Optional[str]) -> bool:
    """{op:'and'|'or', rules:[{var, cmp, value}]} 对冻结上下文求值;任何异常/缺变量 → False。"""
    try:
        ctx = json.loads(context_json) if context_json else {}
        if not isinstance(ctx, dict):
            ctx = {}
        rules = cond.get("rules") or []
        if not rules:
            return False
        results = [_cmp(ctx.get(r.get("var")), r.get("cmp"), r.get("value")) for r in rules]
        return all(results) if cond.get("op") == "and" else any(results)
    except (ValueError, TypeError, AttributeError):
        return False


# ───────────────────────── flow resolution (nodes + edges, implicit-linear) ─────────────────────────

def _node_dict(n: ApprovalFlowNode) -> dict:
    try:
        value = json.loads(n.approver_value_json) if n.approver_value_json else []
    except (ValueError, TypeError):
        value = []
    return {
        "node_key": n.node_key or f"n{n.seq}",
        "node_type": n.node_type or "approval",
        "seq": n.seq,
        "node_name": n.node_name,
        "approver_source": n.approver_source,
        "approver_value": value if isinstance(value, list) else [],
        "multi_mode": n.multi_mode,
        "reject_strategy": n.reject_strategy,
    }


def _edge_dict(e: ApprovalFlowEdge) -> dict:
    try:
        cond = json.loads(e.condition_json) if e.condition_json else None
    except (ValueError, TypeError):
        cond = None
    return {"source": e.source_node_key, "target": e.target_node_key, "condition": cond, "sort_no": e.sort_no or 0}


def _end_node() -> dict:
    return {"node_key": _END_KEY, "node_type": "end", "seq": 9999, "node_name": "结束",
            "approver_source": None, "approver_value": [], "multi_mode": "any", "reject_strategy": "to_initiator"}


def _implicit_linear(nodes: list) -> tuple[list, list]:
    """线性流(无 edge 行):合成 n0→n1→…→n{last}→__end__,并补一个 end 节点。"""
    edges = []
    for i in range(len(nodes) - 1):
        edges.append({"source": nodes[i]["node_key"], "target": nodes[i + 1]["node_key"], "condition": None, "sort_no": 0})
    last_key = nodes[-1]["node_key"] if nodes else "n0"
    edges.append({"source": last_key, "target": _END_KEY, "condition": None, "sort_no": 0})
    return nodes + [_end_node()], edges


def resolve_flow(db: Session, *, biz_type: str, scope_form_id: Optional[int] = None,
                 scope_dept_id: Optional[int] = None) -> tuple[Optional[int], list, list]:
    """解析适用流程的图。优先级:scoped(form) > scoped(dept) > is_default(global) > 内置单节点。
    返回 (flow_id 或 None, nodes[], edges[])。无 edge 行(线性)→ 合成隐式顺序边 + end 节点。"""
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
        defaults = [f for f in flows if f.is_default == 1]
        chosen = defaults[-1] if defaults else None
    if chosen is None:
        nodes, edges = _implicit_linear([dict(DEFAULT_NODE)])
        return None, nodes, edges
    node_rows = db.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == chosen.id, ApprovalFlowNode.is_deleted == 0,
    ).order_by(ApprovalFlowNode.seq.asc(), ApprovalFlowNode.id.asc()).all()
    if not node_rows:
        nodes, edges = _implicit_linear([dict(DEFAULT_NODE)])
        return None, nodes, edges
    nodes = [_node_dict(n) for n in node_rows]
    edge_rows = db.query(ApprovalFlowEdge).filter(
        ApprovalFlowEdge.flow_id == chosen.id, ApprovalFlowEdge.is_deleted == 0,
    ).order_by(ApprovalFlowEdge.sort_no.asc(), ApprovalFlowEdge.id.asc()).all()
    if not edge_rows:
        nodes, edges = _implicit_linear(nodes)
        return chosen.id, nodes, edges
    edges = [_edge_dict(e) for e in edge_rows]
    if not any(n["node_type"] == "end" for n in nodes):
        nodes = nodes + [_end_node()]
    return chosen.id, nodes, edges


# ───────────────────────── graph helpers ─────────────────────────

def _graph_mode(instance: ApprovalInstance) -> bool:
    return instance.runtime_json is not None


def _runtime(instance: ApprovalInstance) -> dict:
    try:
        rt = json.loads(instance.runtime_json) if instance.runtime_json else {}
    except (ValueError, TypeError):
        rt = {}
    rt.setdefault("active", [])
    rt.setdefault("joins", {})
    rt.setdefault("done", [])
    return rt


def _nodes(instance: ApprovalInstance) -> list:
    try:
        n = json.loads(instance.nodes_json) if instance.nodes_json else []
        return n if isinstance(n, list) else []
    except (ValueError, TypeError):
        return []


def _edges(instance: ApprovalInstance) -> list:
    try:
        e = json.loads(instance.edges_json) if instance.edges_json else []
        return e if isinstance(e, list) else []
    except (ValueError, TypeError):
        return []


def _node_by_key(instance: ApprovalInstance, key: Optional[str]) -> Optional[dict]:
    if key is None:
        return None
    for n in _nodes(instance):
        if n.get("node_key") == key:
            return n
    return None


def node_by_key(instance: ApprovalInstance, key: Optional[str]) -> Optional[dict]:
    """公共:按 node_key 取冻结节点 dict。"""
    return _node_by_key(instance, key)


def _node_type_of(instance: ApprovalInstance, key: str) -> str:
    node = _node_by_key(instance, key)
    return node.get("node_type", "approval") if node else "approval"


def _out_edges(instance: ApprovalInstance, key: str) -> list:
    return sorted([e for e in _edges(instance) if e.get("source") == key], key=lambda e: e.get("sort_no", 0))


def _in_edges(instance: ApprovalInstance, key: str) -> list:
    return [e for e in _edges(instance) if e.get("target") == key]


def _prev_approval_nodes(instance: ApprovalInstance, node_key: str) -> list:
    """沿入边回溯,找最近的 approval 前驱(跳过 condition/fork/join)。to_prev 退回用。
    线性流 A→B→C:_prev_approval_nodes(C)=[B]。首节点无前驱 → []。"""
    result: list = []
    seen: set = set()
    frontier = [e.get("source") for e in _in_edges(instance, node_key)]
    guard = 0
    while frontier and guard <= len(_nodes(instance)) + 1:
        nxt: list = []
        for k in frontier:
            if k in seen:
                continue
            seen.add(k)
            if _node_type_of(instance, k) == "approval":
                if k not in result:
                    result.append(k)
            else:  # 非审批节点:继续往上回溯
                nxt.extend(e.get("source") for e in _in_edges(instance, k))
        frontier = nxt
        guard += 1
    return result


def _entry_node_key(nodes: list, edges: list) -> Optional[str]:
    targets = {e.get("target") for e in edges}
    candidates = [n for n in nodes if n.get("node_type") != "end"]
    entries = [n["node_key"] for n in candidates if n["node_key"] not in targets]
    if entries:
        return entries[0]
    return candidates[0]["node_key"] if candidates else (nodes[0]["node_key"] if nodes else None)


def active_node_keys(instance: ApprovalInstance) -> list:
    """公共:当前活动节点 key 列表(graph);legacy → []。"""
    if not _graph_mode(instance):
        return []
    return list(_runtime(instance).get("active", []))


def _sync_seq_shadow(instance: ApprovalInstance, rt: dict) -> None:
    """current_seq 影子 = 活动 approval 节点的最小 seq(读模型/线性测试断言用),无则 total_nodes。"""
    seqs = []
    for k in rt.get("active", []):
        node = _node_by_key(instance, k)
        if node and node.get("node_type", "approval") == "approval":
            seqs.append(node.get("seq", 0))
    instance.current_seq = min(seqs) if seqs else instance.total_nodes


def _save_runtime(instance: ApprovalInstance, rt: dict) -> None:
    instance.runtime_json = json.dumps(rt, ensure_ascii=False)
    _sync_seq_shadow(instance, rt)


# ───────────────────────── approver resolution + tasks ─────────────────────────

def _dept_leader_user_ids(db: Session, instance: ApprovalInstance, value: list) -> set:
    """dept_leader 节点的合法审批人 = 指定部门(approver_value)或【发起人所在部门】的负责人 user_id。"""
    dept_ids = [int(v) for v in value if str(v).isdigit()] if value else []
    if not dept_ids:
        initiator = db.query(UserAccount).filter(UserAccount.username == instance.initiator_user).first()
        if initiator is not None and initiator.department_id:
            dept_ids = [initiator.department_id]
    if not dept_ids:
        return set()
    rows = db.query(Department).filter(Department.id.in_(dept_ids), Department.is_deleted == 0).all()
    return {d.leader_user_id for d in rows if d.leader_user_id}


def _resolve_approver_users(db: Session, node: dict, instance: ApprovalInstance) -> list:
    """会签节点要展开成哪些具体审批人(user_id)。folder_approve / role 无值 / 不可枚举 → []。"""
    src = node.get("approver_source")
    value = node.get("approver_value") or []
    if src == "specified_user":
        return [int(v) for v in value if str(v).isdigit()]
    if src == "role" and value:
        rows = db.query(UserAccount.id).filter(
            UserAccount.role.in_(value), UserAccount.status == "enabled").all()
        return [r[0] for r in rows]
    if src == "dept_leader":
        return sorted(_dept_leader_user_ids(db, instance, value))
    if src == "initiator":
        row = db.query(UserAccount.id).filter(UserAccount.username == instance.initiator_user).first()
        return [row[0]] if row else []
    return []


def _add_task(db: Session, instance: ApprovalInstance, node: dict, assignee_user_id: Optional[int] = None) -> ApprovalTask:
    op = instance.updated_by or "system"
    task = ApprovalTask(
        instance_id=instance.id, project_id=instance.project_id,
        seq=node.get("seq", 0), node_key=node.get("node_key"),
        node_name=node.get("node_name"), approver_source=node.get("approver_source"),
        approver_value_json=json.dumps(node.get("approver_value") or [], ensure_ascii=False),
        assignee_user_id=assignee_user_id, status="pending", created_by=op, updated_by=op,
    )
    db.add(task)
    db.flush()
    return task


def _open_node(db: Session, instance: ApprovalInstance, node: dict) -> None:
    """开一个审批节点的待办。会签(multi_mode='all' 且能枚举出审批人)→ 每人一条;否则一条通用。"""
    assignees = _resolve_approver_users(db, node, instance) if node.get("multi_mode") == "all" else []
    if assignees:
        for uid in assignees:
            _add_task(db, instance, node, assignee_user_id=uid)
    else:
        _add_task(db, instance, node, assignee_user_id=None)


def _pending_tasks_at_node(db: Session, instance: ApprovalInstance, node_key: str) -> list:
    return db.query(ApprovalTask).filter(
        ApprovalTask.instance_id == instance.id,
        ApprovalTask.node_key == node_key,
        ApprovalTask.status == "pending",
        ApprovalTask.is_deleted == 0,
    ).order_by(ApprovalTask.id.asc()).all()


def _actor_task_graph(db: Session, instance: ApprovalInstance, rt: dict,
                      actor_id: Optional[int],
                      user: Optional[UserAccount] = None) -> tuple[Optional[ApprovalTask], Optional[str]]:
    """graph:在活动 approval 节点里找 actor 应处理的待办。优先指派给本人的(会签 / 并行内具名),
    否则节点上的通用待办。返回 (task, node_key)。

    并行多活动节点的通用待办(或签/folder,assignee 为空)会有歧义:同一 actor 在多个分支都"匹配"
    通用待办。给了 user 且通用候选 >1 时,按 actor_authorized 消歧——把 actor 定位到他真正有权的那个
    分支,避免被定位到无权分支后被 decide 的鉴权 403(并行分支审批人互相锁死)。单一候选时信任上游鉴权
    (legacy 单元测试直接 advance 未授权 user 的行为不变)。"""
    approval_active = [k for k in rt.get("active", []) if _node_type_of(instance, k) == "approval"]
    if actor_id is not None:
        for nk in approval_active:
            t = db.query(ApprovalTask).filter(
                ApprovalTask.instance_id == instance.id, ApprovalTask.node_key == nk,
                ApprovalTask.status == "pending", ApprovalTask.is_deleted == 0,
                ApprovalTask.assignee_user_id == actor_id,
            ).order_by(ApprovalTask.id.asc()).first()
            if t is not None:
                return t, nk
    # 通用待办候选(或签/folder)
    generic: list[tuple[str, ApprovalTask]] = []
    for nk in approval_active:
        t = db.query(ApprovalTask).filter(
            ApprovalTask.instance_id == instance.id, ApprovalTask.node_key == nk,
            ApprovalTask.status == "pending", ApprovalTask.is_deleted == 0,
            ApprovalTask.assignee_user_id.is_(None),
        ).order_by(ApprovalTask.id.asc()).first()
        if t is not None:
            generic.append((nk, t))
    if not generic:
        return None, None
    if len(generic) > 1 and user is not None:
        for nk, t in generic:
            if actor_authorized(db, instance=instance, user=user, node=_node_by_key(instance, nk)):
                return t, nk
        return None, None  # 多并行分支均无权 → 不定位(上游据此 403 / 无变化)
    nk0, t0 = generic[0]
    return t0, nk0


# ───────────────────────── auth (node-aware, default-preserving) ─────────────────────────

def _current_node(instance: ApprovalInstance) -> Optional[dict]:
    """legacy:按 current_seq 取节点(bare 实例 / runtime NULL 用)。"""
    nodes = _nodes(instance)
    if 0 <= instance.current_seq < len(nodes):
        return nodes[instance.current_seq]
    return None


def current_node(instance: ApprovalInstance) -> Optional[dict]:
    return _current_node(instance)


def actor_authorized(db: Session, *, instance: ApprovalInstance, user: UserAccount, node: Optional[dict] = None) -> bool:
    """per-node 审批人身份校验。node 给定(graph)用之;否则按 current_seq(legacy)。
    folder_approve / 无节点 → True;admin/superadmin 旁路。"""
    if node is None:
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


def is_default_gate_node(instance: ApprovalInstance, node: Optional[dict] = None) -> bool:
    """当前节点是否走 folder 'approve' 门:默认/folder_approve → True;配置具名节点 → False。"""
    if node is None:
        node = _current_node(instance)
    return node is None or node.get("approver_source") in (None, "folder_approve")


def locate_actor_node(db: Session, *, instance: ApprovalInstance, user: UserAccount):
    """graph:返回 actor 当前要处理的 (task, node dict);legacy/runtime NULL → (None, None)。
    供 decide_* 在鉴权前定位 actor 所在分支节点。"""
    if not _graph_mode(instance):
        return None, None
    rt = _runtime(instance)
    actor_id = user.id if user else None
    task, node_key = _actor_task_graph(db, instance, rt, actor_id, user=user)
    if node_key is None:
        return None, None
    return task, _node_by_key(instance, node_key)


# ───────────────────────── lifecycle ─────────────────────────

def _live_instance(db: Session, target_type: str, target_id: int) -> Optional[ApprovalInstance]:
    return db.query(ApprovalInstance).filter(
        ApprovalInstance.biz_target_type == target_type,
        ApprovalInstance.biz_target_id == target_id,
        ApprovalInstance.status == "running",
        ApprovalInstance.is_deleted == 0,
    ).order_by(ApprovalInstance.id.desc()).first()


def _freeze_context(db: Session, target_type: str, target_id: int) -> dict:
    """条件路由的冻结上下文:submission 取其 data_json(物理列→值);batch/异常 → {}。"""
    if target_type != "submission":
        return {}
    try:
        sub = db.query(FormSubmission).filter(FormSubmission.id == target_id).first()
        if sub is None:
            return {}
        raw = getattr(sub, "data_json", None)
        data = json.loads(raw) if raw else {}
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def start_instance(db: Session, *, biz_type: str, target_type: str, target_id: int,
                   project_id: int, initiator: str, scope_form_id: Optional[int] = None,
                   scope_dept_id: Optional[int] = None) -> ApprovalInstance:
    flow_id, nodes, edges = resolve_flow(db, biz_type=biz_type, scope_form_id=scope_form_id, scope_dept_id=scope_dept_id)
    op = initiator or "system"
    approval_count = sum(1 for n in nodes if n.get("node_type", "approval") == "approval")
    inst = ApprovalInstance(
        flow_id=flow_id, biz_type=biz_type, biz_target_type=target_type, biz_target_id=target_id,
        project_id=project_id, status="running", current_seq=0, total_nodes=max(approval_count, 1),
        initiator_user=initiator,
        nodes_json=json.dumps(nodes, ensure_ascii=False),
        edges_json=json.dumps(edges, ensure_ascii=False),
        runtime_json=json.dumps({"active": [], "joins": {}, "done": []}, ensure_ascii=False),
        context_json=json.dumps(_freeze_context(db, target_type, target_id), ensure_ascii=False),
        created_by=op, updated_by=op,
    )
    db.add(inst)
    db.flush()
    rt = {"active": [], "joins": {}, "done": []}
    _walk(db, inst, rt, _entry_node_key(nodes, edges))
    _save_runtime(inst, rt)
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


def _walk(db: Session, instance: ApprovalInstance, rt: dict, node_key: Optional[str],
          arrived_from: Optional[str] = None, _depth: int = 0) -> None:
    """令牌走图。approval:开待办并停留;condition:按出边求值选一条;parallel_fork:全出边;
    parallel_join:集齐所有入边前缀才继续;end:吸收。不匹配/未知 → fail-closed(吸收,绝不擅自终态)。"""
    if node_key is None:
        return
    # 深度护栏:DAG 最长路 ≤ 节点数;超出 = 有环(校验应已挡掉,bare 实例兜底),吸收而非 RecursionError
    if _depth > len(_nodes(instance)) + 1:
        return
    node = _node_by_key(instance, node_key)
    if node is None:
        return
    t = node.get("node_type", "approval")
    if t == "approval":
        if node_key not in rt["active"]:
            rt["active"].append(node_key)
            _open_node(db, instance, node)
        return
    if t == "condition":
        default_target = None
        for e in _out_edges(instance, node_key):
            cond = e.get("condition")
            if cond is None:
                default_target = e.get("target")
                continue
            if _eval_condition(cond, instance.context_json):
                _walk(db, instance, rt, e.get("target"), node_key, _depth + 1)
                return
        if default_target is not None:
            _walk(db, instance, rt, default_target, node_key, _depth + 1)
        return  # fail-closed:无匹配且无默认 → 吸收,实例保持 running(永不擅自 approved)
    if t == "parallel_fork":
        for e in _out_edges(instance, node_key):
            _walk(db, instance, rt, e.get("target"), node_key, _depth + 1)
        return
    if t == "parallel_join":
        arrived = rt["joins"].setdefault(node_key, [])
        if arrived_from and arrived_from not in arrived:
            arrived.append(arrived_from)
        incoming = {e.get("source") for e in _in_edges(instance, node_key)}
        if incoming and set(arrived) >= incoming:
            del rt["joins"][node_key]
            for e in _out_edges(instance, node_key):
                _walk(db, instance, rt, e.get("target"), node_key, _depth + 1)
        return
    # end / 未知:吸收
    if node_key not in rt["done"]:
        rt["done"].append(node_key)
    return


def _advance_legacy(db: Session, instance: ApprovalInstance, action: str, user: UserAccount,
                    comment: Optional[str]) -> EngineResult:
    """runtime_json IS NULL 的遗留线性路径(bare 实例 / 升级前在跑实例),按 current_seq 推进。"""
    now = _now_bjt()
    operator = user.username if user else "system"
    actor_id = user.id if user else None
    base = db.query(ApprovalTask).filter(
        ApprovalTask.instance_id == instance.id, ApprovalTask.seq == instance.current_seq,
        ApprovalTask.status == "pending", ApprovalTask.is_deleted == 0)
    task = None
    if actor_id is not None:
        task = base.filter(ApprovalTask.assignee_user_id == actor_id).order_by(ApprovalTask.id.asc()).first()
    if task is None:
        task = base.filter(ApprovalTask.assignee_user_id.is_(None)).order_by(ApprovalTask.id.asc()).first()
    if task is not None:
        task.status = _TASK_STATUS_FOR_ACTION.get(action, "approved")
        task.actor_user = operator
        task.action = action
        task.comment = comment
        task.acted_at = now
        task.updated_by = operator
    db.flush()
    if action in ("return", "reject"):
        for t in db.query(ApprovalTask).filter(
                ApprovalTask.instance_id == instance.id, ApprovalTask.seq == instance.current_seq,
                ApprovalTask.status == "pending", ApprovalTask.is_deleted == 0).all():
            t.status = "skipped"
            t.updated_by = operator
            t.updated_at = now
        instance.status = "returned" if action == "return" else "rejected"
        instance.finished_at = now
        instance.updated_by = operator
        return EngineResult(terminal=True, decision=action, instance_status=instance.status)
    remaining = db.query(ApprovalTask).filter(
        ApprovalTask.instance_id == instance.id, ApprovalTask.seq == instance.current_seq,
        ApprovalTask.status == "pending", ApprovalTask.is_deleted == 0).count()
    if remaining > 0:
        instance.updated_by = operator
        return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=instance.current_seq)
    next_seq = instance.current_seq + 1
    if next_seq >= instance.total_nodes:
        instance.status = "approved"
        instance.finished_at = now
        instance.updated_by = operator
        return EngineResult(terminal=True, decision="approve", instance_status="approved")
    instance.current_seq = next_seq
    instance.updated_by = operator
    nodes = _nodes(instance)
    next_node = nodes[next_seq] if next_seq < len(nodes) else dict(DEFAULT_NODE)
    _open_node(db, instance, next_node)
    return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=next_seq)


def _advance_graph(db: Session, instance: ApprovalInstance, action: str, user: UserAccount,
                   comment: Optional[str]) -> EngineResult:
    now = _now_bjt()
    operator = user.username if user else "system"
    actor_id = user.id if user else None
    rt = _runtime(instance)
    task, node_key = _actor_task_graph(db, instance, rt, actor_id, user=user)
    if task is not None:
        task.status = _TASK_STATUS_FOR_ACTION.get(action, "approved")
        task.actor_user = operator
        task.action = action
        task.comment = comment
        task.acted_at = now
        task.updated_by = operator
    db.flush()
    if action in ("return", "reject"):
        # 退回上一节点(to_prev):非终态回弹到最近的 approval 前驱,实例保持 running。
        # 仅 'return' 适用('reject' 驳回恒终态);首节点无前驱 → 退化为退回发起人(终态)。
        cur_node = _node_by_key(instance, node_key) if node_key else None
        if action == "return" and cur_node and cur_node.get("reject_strategy") == "to_prev":
            prev_keys = _prev_approval_nodes(instance, node_key)
            if prev_keys:
                # 本节点其余待办(会签未签者)置 skipped、本节点出 active(actor 自己那条已 returned)
                for t in _pending_tasks_at_node(db, instance, node_key):
                    t.status = "skipped"
                    t.updated_by = operator
                    t.updated_at = now
                if node_key in rt["active"]:
                    rt["active"].remove(node_key)
                # 回弹:重开前驱 approval 节点(它原本已 approved→在 done,挪回 active 重开待办)
                for pk in prev_keys:
                    if pk in rt["done"]:
                        rt["done"].remove(pk)
                    if pk not in rt["active"]:
                        rt["active"].append(pk)
                        _open_node(db, instance, _node_by_key(instance, pk))
                instance.updated_by = operator
                _save_runtime(instance, rt)
                return EngineResult(terminal=False, decision="return", instance_status="running",
                                    next_seq=instance.current_seq)
        for nk in list(rt.get("active", [])):
            for t in _pending_tasks_at_node(db, instance, nk):
                t.status = "skipped"
                t.updated_by = operator
                t.updated_at = now
        instance.status = "returned" if action == "return" else "rejected"
        instance.finished_at = now
        instance.updated_by = operator
        rt["active"] = []
        _save_runtime(instance, rt)
        return EngineResult(terminal=True, decision=action, instance_status=instance.status)
    # approve
    if node_key is None:
        # 没找到 actor 的待办(已签 / 非签字人) → 无变化
        _save_runtime(instance, rt)
        return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=instance.current_seq)
    if _pending_tasks_at_node(db, instance, node_key):
        # 会签未签完,留在本节点
        instance.updated_by = operator
        _save_runtime(instance, rt)
        return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=instance.current_seq)
    # 本节点完成 → 沿出边走图
    if node_key in rt["active"]:
        rt["active"].remove(node_key)
    if node_key not in rt["done"]:
        rt["done"].append(node_key)
    for e in _out_edges(instance, node_key):
        _walk(db, instance, rt, e.get("target"), node_key)
    instance.updated_by = operator
    _save_runtime(instance, rt)
    # 终态门:无活动 approval 节点 且 无半到达 join
    active_approval = any(_node_type_of(instance, k) == "approval" for k in rt.get("active", []))
    if not active_approval and not rt.get("joins"):
        instance.status = "approved"
        instance.finished_at = now
        _save_runtime(instance, rt)
        return EngineResult(terminal=True, decision="approve", instance_status="approved")
    return EngineResult(terminal=False, decision="approve", instance_status="running", next_seq=instance.current_seq)


def advance(db: Session, *, instance: ApprovalInstance, action: str, user: UserAccount,
            comment: Optional[str] = None) -> EngineResult:
    """记录决策并推进。已终态实例幂等返回。runtime NULL → 遗留线性路径;否则图路径。
    内部会 db.flush()(会签计数依赖);调用方(decide_*)随后仍会 flush,无害。"""
    if instance.status != "running":
        return EngineResult(terminal=True, decision=action, instance_status=instance.status)
    if not _graph_mode(instance):
        return _advance_legacy(db, instance, action, user, comment)
    return _advance_graph(db, instance, action, user, comment)
