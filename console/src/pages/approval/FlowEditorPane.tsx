import { useEffect, useState } from 'react';
import { Button, Input, Select, Space, Switch, App, Spin, Tooltip } from 'antd';
import { SaveOutlined, ReloadOutlined } from '@ant-design/icons';
import { fetchApprovalFlow, createApprovalFlow, updateApprovalFlow } from '../../api';
import type { ApprovalFlow, FlowNode, FlowEdge, UserLite } from '../../api/types';
import FlowDesignerCanvas from './FlowDesignerCanvas';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const BIZ_TYPES = [
  { value: 'fill_writeback', label: '填报回写审批' },
  { value: 'fill_revise', label: '填报修订审批' },
  { value: 'ops_writeback', label: '运维回写审批' },
  { value: 'generic', label: '通用审批' },
];

let _nk = 0;
const mkKey = () => `n${Date.now().toString(36)}${(_nk++).toString(36)}`;
const newNode = (): FlowNode => ({ node_key: mkKey(), node_type: 'approval', node_name: '初审', approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' });
const needsValue = (src: string) => src === 'role' || src === 'specified_user';

// 后端可能只回线性节点:补 node_key、无边时合成线性链
function loadGraph(flow: ApprovalFlow): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const src = flow.nodes && flow.nodes.length ? flow.nodes : [];
  const nodes: FlowNode[] = src.map((n, i) => ({ ...n, node_key: n.node_key || `n${i}`, node_type: n.node_type || 'approval' }));
  let edges: FlowEdge[] = (flow.edges || []).map((e) => ({ ...e, condition: e.condition ?? null }));
  if (!edges.length && nodes.length > 1) {
    edges = nodes.slice(0, -1).map((n, i) => ({ source_node_key: n.node_key!, target_node_key: nodes[i + 1].node_key!, condition: null, sort_no: i }));
  }
  return { nodes: nodes.length ? nodes : [newNode()], edges };
}

interface Meta { flow_name: string; biz_type: string; is_default: boolean; status: boolean; remark: string }
const blankMeta = (): Meta => ({ flow_name: '', biz_type: 'fill_writeback', is_default: false, status: true, remark: '' });

interface Props {
  flowId: number | null;          // 初始要编辑的流(null=新建)
  users: UserLite[];
  onSaved: (flow: ApprovalFlow) => void;   // 保存成功:回报给工作台更新页签标题/列表
  onDirtyChange?: (dirty: boolean) => void;  // 有无未保存改动:工作台据此在关页签时提醒
  height?: number;                // 画布高度
}

/** 单个审批流的完整编辑面板(工作台里每个页签一个)。自管状态,切换页签不丢编辑。 */
export default function FlowEditorPane({ flowId, users, onSaved, onDirtyChange, height = 560 }: Props) {
  const { message } = App.useApp();
  const [curId, setCurId] = useState<number | null>(flowId);
  const [meta, setMeta] = useState<Meta>(blankMeta());
  const [nodes, setNodes] = useState<FlowNode[]>([newNode()]);
  const [edges, setEdges] = useState<FlowEdge[]>([]);
  const [loading, setLoading] = useState(flowId != null);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);

  const setClean = () => { setDirty(false); onDirtyChange?.(false); };
  const markDirty = () => { if (!dirty) { setDirty(true); onDirtyChange?.(true); } };

  const loadFlow = (id: number) => {
    setLoading(true);
    fetchApprovalFlow(id)
      .then((flow) => {
        setMeta({ flow_name: flow.flow_name, biz_type: flow.biz_type, is_default: flow.is_default === 1, status: flow.status === 'enabled', remark: flow.remark ?? '' });
        const g = loadGraph(flow);
        setNodes(g.nodes); setEdges(g.edges);
        setClean();  // 刚载入 = 干净(不是用户编辑)
      })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(() => { if (flowId != null) loadFlow(flowId); }, []);  // 挂载时按初始 id 载入

  const patchMeta = (p: Partial<Meta>) => { setMeta((m) => ({ ...m, ...p })); markDirty(); };

  const doSave = async () => {
    if (!meta.flow_name.trim()) { message.error('请输入流程名称'); return; }
    const approvals = nodes.filter((n) => (n.node_type || 'approval') === 'approval');
    if (!approvals.length) { message.error('审批流至少需要一个审批节点'); return; }
    for (const n of nodes) {
      if (!n.node_name.trim()) { message.error('每个节点都要有名称'); return; }
      if ((n.node_type || 'approval') === 'approval' && needsValue(n.approver_source) && !n.approver_value.length) {
        message.error(`节点「${n.node_name}」需要指定审批人`); return;
      }
    }
    for (const n of nodes.filter((x) => x.node_type === 'condition')) {
      const outs = edges.filter((e) => e.source_node_key === n.node_key);
      if (outs.filter((e) => !e.condition).length !== 1) { message.error(`条件节点「${n.node_name}」需要且仅需一条无条件默认出边`); return; }
    }
    const payload: any = {
      flow_name: meta.flow_name.trim(), biz_type: meta.biz_type,
      is_default: meta.is_default ? 1 : 0, status: meta.status ? 'enabled' : 'disabled',
      remark: meta.remark.trim() || null,
      nodes: nodes.map((n) => ({
        node_key: n.node_key, node_type: n.node_type || 'approval', node_name: n.node_name.trim(),
        approver_source: n.approver_source, approver_value: needsValue(n.approver_source) ? n.approver_value : [],
        multi_mode: n.multi_mode, reject_strategy: n.reject_strategy,
      })),
      edges: edges.length ? edges.map((e, i) => ({
        source_node_key: e.source_node_key, target_node_key: e.target_node_key,
        condition: e.condition || null, sort_no: e.sort_no ?? i,
      })) : null,
    };
    setSaving(true);
    try {
      const saved = curId == null ? await createApprovalFlow(payload) : await updateApprovalFlow(curId, payload);
      setCurId(saved.id);
      message.success(curId == null ? '已新建审批流' : '已保存');
      setClean();
      onSaved(saved);
    } catch (e) { message.error(errText(e)); }
    finally { setSaving(false); }
  };

  if (loading) return <div style={{ padding: 60, textAlign: 'center' }}><Spin /></div>;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* 顶部元信息(横排紧凑)+ 保存 */}
      <Space wrap size={12} align="end" style={{ rowGap: 8 }}>
        <Field label="流程名称" required>
          <Input style={{ width: 220 }} placeholder="如:填报回写两级审批" value={meta.flow_name}
            onChange={(e) => patchMeta({ flow_name: e.target.value })} />
        </Field>
        <Field label="业务类型">
          <Select style={{ width: 160 }} options={BIZ_TYPES} value={meta.biz_type} onChange={(v) => patchMeta({ biz_type: v })} />
        </Field>
        <Field label="默认流">
          <Switch checkedChildren="默认" unCheckedChildren="非默认" checked={meta.is_default} onChange={(v) => patchMeta({ is_default: v })} />
        </Field>
        <Field label="状态">
          <Switch checkedChildren="启用" unCheckedChildren="停用" checked={meta.status} onChange={(v) => patchMeta({ status: v })} />
        </Field>
        <Field label="备注">
          <Input style={{ width: 200 }} placeholder="可选" allowClear value={meta.remark} onChange={(e) => patchMeta({ remark: e.target.value })} />
        </Field>
        <div style={{ flex: 1 }} />
        {curId != null && (
          <Tooltip title="放弃改动,重新载入已保存版本">
            <Button icon={<ReloadOutlined />} onClick={() => loadFlow(curId)} />
          </Tooltip>
        )}
        <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={doSave}>保存</Button>
      </Space>

      <FlowDesignerCanvas nodes={nodes} edges={edges} users={users} height={height}
        onChange={(n, e) => { setNodes(n); setEdges(e); markDirty(); }} />
    </div>
  );
}

function Field({ label, required, children }: { label: string; required?: boolean; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <span style={{ fontSize: 12, color: '#86909c' }}>{required && <span style={{ color: '#ff4d4f' }}>* </span>}{label}</span>
      {children}
    </div>
  );
}
