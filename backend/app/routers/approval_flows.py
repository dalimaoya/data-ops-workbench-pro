"""Approval flow DEFINITION APIs — v6 审批管理 P2.1(流程编辑).

只做"审批流定义"(模板):线性多级节点 + 每节点审批人来源。运行时引擎
(ApprovalInstance/Task)与对现有审批的收编为 P2.2,本路由不触碰任何现有审批链。
写操作 require admin(superadmin 自动放行);读对所有登录用户开放。
"""

from __future__ import annotations

import json
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalFlow, ApprovalFlowEdge, ApprovalFlowNode, UserAccount, _now_bjt
from app.utils.audit import log_operation
from app.utils.auth import get_current_user, require_role
from app.i18n import t

router = APIRouter(prefix="/api/approval-flows", tags=["审批管理"])

_BIZ_TYPES = {"fill_writeback", "fill_revise", "ops_writeback", "generic"}
_SCOPE_TYPES = {"global", "form", "dept"}
_APPROVER_SOURCES = {"role", "dept_leader", "specified_user", "initiator"}
_MULTI_MODES = {"any", "all"}
_REJECT_STRATEGIES = {"to_initiator", "to_prev"}
# 这两个来源必须带审批人取值(角色名 / 用户 id);dept_leader / initiator 运行时解析,无需取值。
_VALUE_REQUIRED_SOURCES = {"role", "specified_user"}
_NODE_TYPES = {"approval", "condition", "parallel_fork", "parallel_join", "end"}
_CMP_OPS = {"eq", "ne", "gt", "gte", "lt", "lte", "in", "nin"}


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


def _load_value(node: ApprovalFlowNode) -> list:
    if not node.approver_value_json:
        return []
    try:
        v = json.loads(node.approver_value_json)
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def _node_to_item(node: ApprovalFlowNode) -> dict:
    return {
        "id": node.id,
        "node_key": node.node_key or f"n{node.seq}",
        "node_type": node.node_type or "approval",
        "node_name": node.node_name,
        "seq": node.seq,
        "approver_source": node.approver_source,
        "approver_value": _load_value(node),
        "multi_mode": node.multi_mode,
        "reject_strategy": node.reject_strategy,
    }


def _edge_to_item(e: ApprovalFlowEdge) -> dict:
    try:
        cond = json.loads(e.condition_json) if e.condition_json else None
    except (ValueError, TypeError):
        cond = None
    return {"id": e.id, "source_node_key": e.source_node_key, "target_node_key": e.target_node_key,
            "condition": cond, "sort_no": e.sort_no}


def _flow_to_item(flow: ApprovalFlow, *, node_count: Optional[int] = None,
                  nodes: Optional[List[ApprovalFlowNode]] = None,
                  edges: Optional[List[ApprovalFlowEdge]] = None) -> dict:
    item = {
        "id": flow.id,
        "flow_name": flow.flow_name,
        "biz_type": flow.biz_type,
        "scope_type": flow.scope_type,
        "scope_id": flow.scope_id,
        "status": flow.status,
        "is_default": flow.is_default,
        "remark": flow.remark,
        "node_count": node_count if node_count is not None else (len(nodes) if nodes is not None else 0),
    }
    if nodes is not None:
        item["nodes"] = [_node_to_item(n) for n in nodes]
        if edges:
            item["edges"] = [_edge_to_item(e) for e in edges]
        else:
            # 线性流(无 edge 行):合成 n0→n1→… 链供前端/画布展示
            item["edges"] = [
                {"id": None, "source_node_key": nodes[i].node_key or f"n{i}",
                 "target_node_key": nodes[i + 1].node_key or f"n{i + 1}", "condition": None, "sort_no": 0}
                for i in range(len(nodes) - 1)
            ]
    return item


def _get_flow(db: Session, flow_id: int) -> ApprovalFlow:
    flow = db.query(ApprovalFlow).filter(
        ApprovalFlow.id == flow_id,
        ApprovalFlow.is_deleted == 0,
    ).first()
    if flow is None:
        raise HTTPException(404, t("approval_flow.not_found"))
    return flow


def _flow_nodes(db: Session, flow_id: int) -> List[ApprovalFlowNode]:
    return db.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == flow_id,
        ApprovalFlowNode.is_deleted == 0,
    ).order_by(ApprovalFlowNode.seq.asc(), ApprovalFlowNode.id.asc()).all()


class NodeInput(BaseModel):
    node_name: str = Field(..., min_length=1, max_length=128)
    node_key: Optional[str] = Field(None, max_length=64)  # 图模式必填;线性留空自动 'n{idx}'
    node_type: str = "approval"  # approval / condition / parallel_fork / parallel_join / end
    approver_source: Optional[str] = None  # 仅 approval 节点需要
    approver_value: List[str] = Field(default_factory=list)
    multi_mode: str = "any"
    reject_strategy: str = "to_initiator"


class EdgeInput(BaseModel):
    source_node_key: str = Field(..., max_length=64)
    target_node_key: str = Field(..., max_length=64)
    condition: Optional[dict] = None  # {op:'and'|'or', rules:[{var,cmp,value}]};None=无条件/默认边
    sort_no: int = 0


class FlowCreateRequest(BaseModel):
    flow_name: str = Field(..., min_length=1, max_length=128)
    biz_type: str
    scope_type: str = "global"
    scope_id: Optional[int] = None
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    is_default: int = 0
    remark: Optional[str] = Field(None, max_length=500)
    nodes: List[NodeInput] = Field(default_factory=list)
    edges: Optional[List[EdgeInput]] = None  # 给了 = 非线性图;留空 = 线性(引擎合成隐式顺序边)


class FlowUpdateRequest(BaseModel):
    flow_name: Optional[str] = Field(None, min_length=1, max_length=128)
    biz_type: Optional[str] = None
    scope_type: Optional[str] = None
    scope_id: Optional[int] = None
    status: Optional[str] = Field(None, pattern="^(enabled|disabled)$")
    is_default: Optional[int] = None
    remark: Optional[str] = Field(None, max_length=500)
    nodes: Optional[List[NodeInput]] = None  # 给了就整体替换节点
    edges: Optional[List[EdgeInput]] = None  # 给了就整体替换连线


def _validate_nodes(nodes: List[NodeInput]) -> None:
    if not nodes:
        raise HTTPException(400, t("approval_flow.node_required"))
    for n in nodes:
        if n.node_type not in _NODE_TYPES:
            raise HTTPException(400, t("approval_flow.invalid_node_config"))
        if n.node_type == "approval":
            if n.approver_source not in _APPROVER_SOURCES:
                raise HTTPException(400, t("approval_flow.invalid_approver_source"))
            if n.multi_mode not in _MULTI_MODES or n.reject_strategy not in _REJECT_STRATEGIES:
                raise HTTPException(400, t("approval_flow.invalid_node_config"))
            if n.approver_source in _VALUE_REQUIRED_SOURCES and not [v for v in n.approver_value if v.strip()]:
                raise HTTPException(400, t("approval_flow.approver_value_required"))


def _validate_condition(cond) -> None:
    if not isinstance(cond, dict) or cond.get("op") not in ("and", "or"):
        raise HTTPException(400, t("approval_flow.invalid_condition"))
    rules = cond.get("rules")
    if not isinstance(rules, list) or not rules:
        raise HTTPException(400, t("approval_flow.invalid_condition"))
    for r in rules:
        if not isinstance(r, dict) or not r.get("var") or r.get("cmp") not in _CMP_OPS:
            raise HTTPException(400, t("approval_flow.invalid_condition"))


def _validate_graph(nodes: List[NodeInput], edges: List[EdgeInput]) -> None:
    """非线性图完整性。引擎容不下的结构必须在保存时挡掉,否则运行期会崩(环→RecursionError)
    或静默漏审(多入口/孤岛节点的审批人被跳过)。校验:① node_key 唯一非空;② 边引用合法、
    无自环;③ 条件合法、条件节点恰好一条默认出边;④ 恰好一个入口;⑤ 全节点从入口可达;⑥ 无环。"""
    keys = [n.node_key for n in nodes]
    if any(not k for k in keys) or len(set(keys)) != len(keys):
        raise HTTPException(400, t("approval_flow.invalid_node_key"))
    keyset = set(keys)
    for e in edges:
        if e.source_node_key not in keyset or e.target_node_key not in keyset:
            raise HTTPException(400, t("approval_flow.invalid_edge_ref"))
        if e.source_node_key == e.target_node_key:  # 自环 = 1 节点环,运行期会无限递归
            raise HTTPException(400, t("approval_flow.invalid_edge_ref"))
        if e.condition is not None:
            _validate_condition(e.condition)
    for n in nodes:
        if n.node_type == "condition":
            outs = [e for e in edges if e.source_node_key == n.node_key]
            # 恰好一条默认边:没有→fail-closed 死分支;多条→除排序最末的全是哑边
            if sum(1 for e in outs if e.condition is None) != 1:
                raise HTTPException(400, t("approval_flow.condition_needs_default"))
    # 入口:非 end 且无入边者,必须恰好一个(引擎只从单一入口起走,多入口=其余分支静默不激活)
    targets = {e.target_node_key for e in edges}
    entries = [n.node_key for n in nodes if n.node_type != "end" and n.node_key not in targets]
    if len(entries) != 1:
        raise HTTPException(400, t("approval_flow.no_entry"))
    # 从入口 DFS:on_path 检回边(环)、visited 检可达性
    adj: dict = {}
    for e in edges:
        adj.setdefault(e.source_node_key, []).append(e.target_node_key)
    visited: set = set()
    on_path: set = set()

    def _dfs(k: str) -> None:
        visited.add(k)
        on_path.add(k)
        for nxt in adj.get(k, []):
            if nxt in on_path:
                raise HTTPException(400, t("approval_flow.cycle"))
            if nxt not in visited:
                _dfs(nxt)
        on_path.discard(k)

    _dfs(entries[0])
    if any(n.node_type != "end" and n.node_key not in visited for n in nodes):
        raise HTTPException(400, t("approval_flow.unreachable_node"))
    # 并行 join 可满足性:join 引擎需集齐【所有】入边前驱才放行。若 join 与其 fork 之间有 condition
    # 节点,条件只会路由到一条出边 → 另一分支永不到达 → join 永不放行 → 实例死锁在 running。
    # 保守规则:从 join 反向 BFS 到 fork 边界,途中遇 condition 即拒(宁可过严不放过死锁图)。
    radj: dict = {}
    for e in edges:
        radj.setdefault(e.target_node_key, []).append(e.source_node_key)
    ntype = {n.node_key: n.node_type for n in nodes}
    for n in nodes:
        if n.node_type != "parallel_join":
            continue
        stack = list(radj.get(n.node_key, []))
        seen_back: set = set()
        while stack:
            k = stack.pop()
            if k in seen_back:
                continue
            seen_back.add(k)
            if ntype.get(k) == "parallel_fork":
                continue  # 并行区域边界,停
            if ntype.get(k) == "condition":
                raise HTTPException(400, t("approval_flow.join_unsatisfiable"))
            stack.extend(radj.get(k, []))


def _flow_edges(db: Session, flow_id: int) -> List[ApprovalFlowEdge]:
    return db.query(ApprovalFlowEdge).filter(
        ApprovalFlowEdge.flow_id == flow_id, ApprovalFlowEdge.is_deleted == 0,
    ).order_by(ApprovalFlowEdge.sort_no.asc(), ApprovalFlowEdge.id.asc()).all()


def _replace_nodes(db: Session, flow: ApprovalFlow, nodes: List[NodeInput], operator: str) -> None:
    """整体替换节点:软删旧节点,按顺序写入新节点(seq=下标;node_key 留空补 'n{idx}')。"""
    now = _now_bjt()
    db.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == flow.id,
        ApprovalFlowNode.is_deleted == 0,
    ).update({ApprovalFlowNode.is_deleted: 1, ApprovalFlowNode.updated_by: operator, ApprovalFlowNode.updated_at: now},
             synchronize_session=False)
    for idx, n in enumerate(nodes):
        is_approval = n.node_type == "approval"
        value = [v for v in n.approver_value if v.strip()] if (is_approval and n.approver_source in _VALUE_REQUIRED_SOURCES) else []
        db.add(ApprovalFlowNode(
            flow_id=flow.id,
            node_name=n.node_name.strip(),
            seq=idx,
            node_key=(n.node_key or f"n{idx}"),
            node_type=n.node_type,
            approver_source=(n.approver_source if is_approval and n.approver_source else "folder_approve"),
            approver_value_json=json.dumps(value, ensure_ascii=False) if value else None,
            multi_mode=n.multi_mode,
            reject_strategy=n.reject_strategy,
            created_by=operator,
            updated_by=operator,
        ))


def _replace_edges(db: Session, flow: ApprovalFlow, edges: List[EdgeInput], operator: str) -> None:
    """整体替换连线:软删旧边,写入新边。"""
    now = _now_bjt()
    db.query(ApprovalFlowEdge).filter(
        ApprovalFlowEdge.flow_id == flow.id,
        ApprovalFlowEdge.is_deleted == 0,
    ).update({ApprovalFlowEdge.is_deleted: 1, ApprovalFlowEdge.updated_by: operator, ApprovalFlowEdge.updated_at: now},
             synchronize_session=False)
    for e in edges:
        db.add(ApprovalFlowEdge(
            flow_id=flow.id,
            source_node_key=e.source_node_key,
            target_node_key=e.target_node_key,
            condition_json=json.dumps(e.condition, ensure_ascii=False) if e.condition else None,
            sort_no=e.sort_no,
            created_by=operator,
            updated_by=operator,
        ))


def _apply_default_exclusivity(db: Session, flow: ApprovalFlow) -> None:
    """is_default=1 时,清掉同 biz_type 其它流的 default(每 biz_type 至多一个兜底流)。"""
    if not flow.is_default:
        return
    db.query(ApprovalFlow).filter(
        ApprovalFlow.biz_type == flow.biz_type,
        ApprovalFlow.id != flow.id,
        ApprovalFlow.is_deleted == 0,
        ApprovalFlow.is_default == 1,
    ).update({ApprovalFlow.is_default: 0}, synchronize_session=False)


@router.get("")
def list_approval_flows(
    biz_type: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """审批流列表(带节点数)。可按 biz_type 过滤。"""
    q = db.query(ApprovalFlow).filter(ApprovalFlow.is_deleted == 0)
    if biz_type:
        q = q.filter(ApprovalFlow.biz_type == biz_type)
    flows = q.order_by(ApprovalFlow.biz_type.asc(), ApprovalFlow.id.asc()).all()
    counts = dict(
        db.query(ApprovalFlowNode.flow_id, func.count(ApprovalFlowNode.id))
        .filter(ApprovalFlowNode.is_deleted == 0)
        .group_by(ApprovalFlowNode.flow_id).all()
    ) if flows else {}
    return {"items": [_flow_to_item(f, node_count=counts.get(f.id, 0)) for f in flows]}


@router.get("/{flow_id}")
def get_approval_flow(
    flow_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    """审批流详情(含有序节点 + 连线;线性流合成隐式 n0→n1 链)。"""
    flow = _get_flow(db, flow_id)
    return _flow_to_item(flow, nodes=_flow_nodes(db, flow.id), edges=_flow_edges(db, flow.id))


@router.post("")
def create_approval_flow(
    body: FlowCreateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    name = body.flow_name.strip()
    if not name:
        raise HTTPException(400, t("approval_flow.name_required"))
    if body.biz_type not in _BIZ_TYPES:
        raise HTTPException(400, t("approval_flow.invalid_biz_type"))
    if body.scope_type not in _SCOPE_TYPES:
        raise HTTPException(400, t("approval_flow.invalid_scope_type"))
    _validate_nodes(body.nodes)
    if body.edges is not None:
        _validate_graph(body.nodes, body.edges)
    operator = _username(user)
    flow = ApprovalFlow(
        flow_name=name,
        biz_type=body.biz_type,
        scope_type=body.scope_type,
        scope_id=(body.scope_id if body.scope_type != "global" else None),
        status=body.status,
        is_default=1 if body.is_default else 0,
        remark=body.remark,
        created_by=operator,
        updated_by=operator,
    )
    db.add(flow)
    db.flush()
    _replace_nodes(db, flow, body.nodes, operator)
    if body.edges is not None:
        _replace_edges(db, flow, body.edges, operator)
    _apply_default_exclusivity(db, flow)
    log_operation(db, "审批管理", "新建审批流", "success", target_id=flow.id,
                  target_name=flow.flow_name, message=f"新建审批流：{flow.flow_name}", operator=operator)
    db.commit()
    db.refresh(flow)
    return _flow_to_item(flow, nodes=_flow_nodes(db, flow.id), edges=_flow_edges(db, flow.id))


@router.put("/{flow_id}")
def update_approval_flow(
    flow_id: int,
    body: FlowUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    flow = _get_flow(db, flow_id)
    operator = _username(user)
    if body.flow_name is not None:
        name = body.flow_name.strip()
        if not name:
            raise HTTPException(400, t("approval_flow.name_required"))
        flow.flow_name = name
    if body.biz_type is not None:
        if body.biz_type not in _BIZ_TYPES:
            raise HTTPException(400, t("approval_flow.invalid_biz_type"))
        flow.biz_type = body.biz_type
    if body.scope_type is not None:
        if body.scope_type not in _SCOPE_TYPES:
            raise HTTPException(400, t("approval_flow.invalid_scope_type"))
        flow.scope_type = body.scope_type
        flow.scope_id = None if body.scope_type == "global" else flow.scope_id
    if body.scope_id is not None and flow.scope_type != "global":
        flow.scope_id = body.scope_id
    if body.status is not None:
        flow.status = body.status
    if body.is_default is not None:
        flow.is_default = 1 if body.is_default else 0
    if body.remark is not None:
        flow.remark = body.remark
    if body.nodes is not None:
        _validate_nodes(body.nodes)
        if body.edges is not None:
            _validate_graph(body.nodes, body.edges)
        _replace_nodes(db, flow, body.nodes, operator)
        # 替换节点时同步替换连线:给了 edges = 非线性;没给 = 清空回到线性
        _replace_edges(db, flow, body.edges if body.edges is not None else [], operator)
    flow.updated_by = operator
    flow.updated_at = _now_bjt()
    _apply_default_exclusivity(db, flow)
    log_operation(db, "审批管理", "更新审批流", "success", target_id=flow.id,
                  target_name=flow.flow_name, message=f"更新审批流：{flow.flow_name}", operator=operator)
    db.commit()
    db.refresh(flow)
    return _flow_to_item(flow, nodes=_flow_nodes(db, flow.id), edges=_flow_edges(db, flow.id))


@router.delete("/{flow_id}")
def delete_approval_flow(
    flow_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    flow = _get_flow(db, flow_id)
    operator = _username(user)
    now = _now_bjt()
    flow.is_deleted = 1
    flow.updated_by = operator
    flow.updated_at = now
    db.query(ApprovalFlowNode).filter(
        ApprovalFlowNode.flow_id == flow.id,
        ApprovalFlowNode.is_deleted == 0,
    ).update({ApprovalFlowNode.is_deleted: 1, ApprovalFlowNode.updated_by: operator, ApprovalFlowNode.updated_at: now},
             synchronize_session=False)
    db.query(ApprovalFlowEdge).filter(
        ApprovalFlowEdge.flow_id == flow.id,
        ApprovalFlowEdge.is_deleted == 0,
    ).update({ApprovalFlowEdge.is_deleted: 1, ApprovalFlowEdge.updated_by: operator, ApprovalFlowEdge.updated_at: now},
             synchronize_session=False)
    log_operation(db, "审批管理", "删除审批流", "success", target_id=flow.id,
                  target_name=flow.flow_name, message=f"删除审批流：{flow.flow_name}", operator=operator)
    db.commit()
    return {"detail": "已删除"}
