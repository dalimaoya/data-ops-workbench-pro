import { useEffect, useMemo, useState } from 'react';
import { Button, Input, Select, Space, Typography, Tag, Empty, Dropdown, App, Modal } from 'antd';
import {
  DeleteOutlined, PlusOutlined, ApartmentOutlined, BranchesOutlined,
  ForkOutlined, MergeCellsOutlined, NodeIndexOutlined, PlayCircleOutlined, CheckCircleOutlined,
} from '@ant-design/icons';
import type { FlowNode, FlowEdge, UserLite } from '../../api/types';

const APPROVER_SOURCES = [
  { value: 'dept_leader', label: '部门负责人' }, { value: 'role', label: '按平台角色' },
  { value: 'specified_user', label: '指定人员' }, { value: 'initiator', label: '发起人本人' },
];
const ROLES = [
  { value: 'superadmin', label: '超级管理员' }, { value: 'admin', label: '管理员' },
  { value: 'operator', label: '运维' }, { value: 'filler', label: '填报员' }, { value: 'viewer', label: '查看者' },
];
const MULTI_MODES = [{ value: 'any', label: '或签（一人通过即可）' }, { value: 'all', label: '会签（需全部通过）' }];
const REJECT_STRATEGIES = [{ value: 'to_initiator', label: '退回发起人' }, { value: 'to_prev', label: '退回上一节点' }];
const CMP_OPS = [
  { value: 'gt', label: '>' }, { value: 'gte', label: '≥' }, { value: 'lt', label: '<' }, { value: 'lte', label: '≤' },
  { value: 'eq', label: '=' }, { value: 'ne', label: '≠' },
];
const TYPE_META: Record<string, { label: string; color: string; icon: any }> = {
  approval: { label: '审批', color: '#1677ff', icon: <ApartmentOutlined /> },
  condition: { label: '条件', color: '#fa8c16', icon: <BranchesOutlined /> },
  parallel_fork: { label: '并行分叉', color: '#722ed1', icon: <ForkOutlined /> },
  parallel_join: { label: '并行合并', color: '#722ed1', icon: <MergeCellsOutlined /> },
};
const needsValue = (s: string) => s === 'role' || s === 'specified_user';

const COL_W = 200;
const ROW_H = 96;
const NODE_W = 150;
const NODE_H = 56;

interface Props {
  nodes: FlowNode[];
  edges: FlowEdge[];
  users: UserLite[];
  onChange: (nodes: FlowNode[], edges: FlowEdge[]) => void;
  height?: number;  // 画布高度(全页工作台给更大空间)
}

let _seq = 0;
const newKey = () => `g${Date.now().toString(36)}${(_seq++).toString(36)}`;

export default function FlowDesignerCanvas({ nodes, edges, users, onChange, height = 420 }: Props) {
  const { message } = App.useApp();
  const [sel, setSel] = useState<string | null>(null);          // selected node_key
  const [selEdge, setSelEdge] = useState<number | null>(null);  // selected edge index
  const [connectMode, setConnectMode] = useState(false);        // 连线模式开关
  const [connectFrom, setConnectFrom] = useState<string | null>(null);  // 已选起点(模式内,未选为 null)
  const [condEdge, setCondEdge] = useState<number | null>(null);

  const userOptions = users.map((u) => ({ value: String(u.id), label: `${u.display_name || u.username}（${u.username}）` }));
  const node = nodes.find((n) => n.node_key === sel) || null;

  const exitConnect = () => { setConnectMode(false); setConnectFrom(null); };
  // 连线模式下 Esc 退出
  useEffect(() => {
    if (!connectMode) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') exitConnect(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [connectMode]);

  // 自动布局:从入口按 BFS 分层(列=深度,行=同层堆叠)
  const layout = useMemo(() => {
    const pos: Record<string, { x: number; y: number; col: number }> = {};
    const targets = new Set(edges.map((e) => e.target_node_key));
    const roots = nodes.filter((n) => !targets.has(n.node_key!));
    const adj: Record<string, string[]> = {};
    edges.forEach((e) => { (adj[e.source_node_key] ||= []).push(e.target_node_key); });
    const depth: Record<string, number> = {};
    const q = (roots.length ? roots : nodes.slice(0, 1)).map((n) => n.node_key!);
    q.forEach((k) => (depth[k] = 0));
    let i = 0;
    const seen = new Set(q);
    while (i < q.length) {
      const k = q[i++];
      (adj[k] || []).forEach((t) => {
        depth[t] = Math.max(depth[t] ?? 0, (depth[k] ?? 0) + 1);
        if (!seen.has(t)) { seen.add(t); q.push(t); }
      });
    }
    nodes.forEach((n) => { if (depth[n.node_key!] == null) depth[n.node_key!] = 0; });
    const rowOf: Record<number, number> = {};
    nodes.slice().sort((a, b) => (depth[a.node_key!] - depth[b.node_key!])).forEach((n) => {
      const c = depth[n.node_key!];
      const r = rowOf[c] ?? 0; rowOf[c] = r + 1;
      pos[n.node_key!] = { x: 30 + c * COL_W, y: 20 + r * ROW_H, col: c };
    });
    const width = 30 + (Math.max(0, ...Object.values(depth)) + 1) * COL_W + 60;
    const height = 20 + Math.max(1, ...Object.values(rowOf)) * ROW_H + 30;
    return { pos, width, height };
  }, [nodes, edges]);

  const update = (nx: FlowNode[], ex: FlowEdge[]) => onChange(nx, ex);
  const patchNode = (key: string, patch: Partial<FlowNode>) =>
    update(nodes.map((n) => (n.node_key === key ? { ...n, ...patch } : n)), edges);

  const addNode = (node_type: string) => {
    const k = newKey();
    const base: FlowNode = {
      node_key: k, node_type, node_name: TYPE_META[node_type]?.label || '节点',
      approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator',
    };
    update([...nodes, base], edges);
    setSel(k); setSelEdge(null);
  };

  const removeNode = (key: string) => {
    update(nodes.filter((n) => n.node_key !== key),
      edges.filter((e) => e.source_node_key !== key && e.target_node_key !== key));
    setSel(null); setSelEdge(null); setCondEdge(null);
    if (connectFrom === key) setConnectFrom(null);  // 删掉起点节点 → 清掉悬空起点,避免连出脏边
  };

  // 连线模式:第一次点节点选【起点】,第二次点另一个节点连成边(留在模式内,可连多条);点起点本身取消选择。
  const onNodeClick = (key: string) => {
    if (connectMode) {
      if (!connectFrom) { setConnectFrom(key); return; }       // 选起点
      if (connectFrom === key) { setConnectFrom(null); return; } // 再点起点 → 取消
      if (edges.some((e) => e.source_node_key === connectFrom && e.target_node_key === key)) {
        message.warning('这两个节点已连过线');
      } else {
        update(nodes, [...edges, { source_node_key: connectFrom, target_node_key: key, condition: null, sort_no: edges.length }]);
        const sn = nodes.find((n) => n.node_key === connectFrom)?.node_name;
        const tn = nodes.find((n) => n.node_key === key)?.node_name;
        message.success(`已连线:${sn} → ${tn}`);
      }
      setConnectFrom(null);  // 起点复位,可继续连下一条
      return;
    }
    setSel(key); setSelEdge(null);
  };

  // 从指定节点发起连线(节点属性面板里的"从此连线"入口,最直观)
  const startConnectFrom = (key: string) => { setConnectMode(true); setConnectFrom(key); setSel(null); setSelEdge(null); };

  const edgePath = (e: FlowEdge) => {
    const s = layout.pos[e.source_node_key]; const t = layout.pos[e.target_node_key];
    if (!s || !t) return '';
    const x1 = s.x + NODE_W, y1 = s.y + NODE_H / 2;
    const x2 = t.x, y2 = t.y + NODE_H / 2;
    const mx = (x1 + x2) / 2;
    return `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
  };

  return (
    <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
      {/* 画布 */}
      <div style={{ flex: '1 1 0', minWidth: 0 }}>
        <Space style={{ marginBottom: 8 }} wrap>
          <Dropdown menu={{ items: [
            { key: 'approval', label: '审批节点', icon: <ApartmentOutlined /> },
            { key: 'condition', label: '条件分支', icon: <BranchesOutlined /> },
            { key: 'parallel_fork', label: '并行分叉', icon: <ForkOutlined /> },
            { key: 'parallel_join', label: '并行合并', icon: <MergeCellsOutlined /> },
          ], onClick: ({ key }) => addNode(key) }}>
            <Button icon={<PlusOutlined />}>添加节点 ▾</Button>
          </Dropdown>
          <Button icon={<NodeIndexOutlined />} type={connectMode ? 'primary' : 'default'} danger={connectMode}
            onClick={() => (connectMode ? exitConnect() : setConnectMode(true))}>
            {connectMode ? (connectFrom ? '连线中:点【终点】节点' : '连线中:点【起点】节点') : '连线'}
          </Button>
          {connectMode
            ? <Typography.Text type="warning" style={{ fontSize: 12 }}>
                {connectFrom ? '已选起点(绿框),再点一个节点作终点;Esc 退出' : '先点一个节点作起点,再点另一个作终点;Esc 退出'}
              </Typography.Text>
            : <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                点节点编辑 · 「连线」依次点起点/终点(或选中节点后用面板「从此连线」)· 无出边的节点即终点
              </Typography.Text>}
        </Space>
        <div style={{ position: 'relative', border: '1px solid #f0f0f0', borderRadius: 8, background: '#fafbfc',
          height, overflow: 'auto' }}>
          <div style={{ position: 'relative', width: layout.width, height: Math.max(height - 20, layout.height) }}>
            {nodes.length === 0 && <Empty description="点「添加节点」开始编排" style={{ marginTop: 110 }} />}
            <svg width={layout.width} height={Math.max(height - 20, layout.height)} style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
              <defs>
                <marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                  <path d="M0,0 L8,4 L0,8 Z" fill="#bfbfbf" />
                </marker>
              </defs>
              {edges.map((e, idx) => (
                <g key={idx} style={{ pointerEvents: 'stroke', cursor: 'pointer' }}
                  onClick={() => { setSelEdge(idx); setSel(null); }}>
                  <path d={edgePath(e)} fill="none" stroke="transparent" strokeWidth={12} />
                  <path d={edgePath(e)} fill="none" stroke={selEdge === idx ? '#1677ff' : '#bfbfbf'}
                    strokeWidth={selEdge === idx ? 2.5 : 1.5} markerEnd="url(#arr)"
                    strokeDasharray={e.condition ? '5 3' : undefined} />
                </g>
              ))}
            </svg>
            {/* 入口提示 */}
            {nodes.length > 0 && (
              <Tag color="default" icon={<PlayCircleOutlined />}
                style={{ position: 'absolute', left: 8, top: layout.pos[nodes.find((n) => !edges.some((e) => e.target_node_key === n.node_key))?.node_key || nodes[0].node_key!]?.y + NODE_H / 2 - 11 || 24, borderRadius: 12 }}>起</Tag>
            )}
            {nodes.map((n) => {
              const p = layout.pos[n.node_key!]; if (!p) return null;
              const meta = TYPE_META[n.node_type || 'approval'] || TYPE_META.approval;
              const isSink = !edges.some((e) => e.source_node_key === n.node_key);
              const isSource = connectFrom === n.node_key;
              const border = isSource ? '#52c41a' : (sel === n.node_key ? meta.color : '#e5e6eb');
              const bg = isSource ? '#f6ffed' : (sel === n.node_key ? '#e6f4ff' : '#fff');
              const ring = isSource ? '0 0 0 3px #52c41a40' : (sel === n.node_key ? `0 0 0 3px ${meta.color}22` : '0 1px 3px #0000000d');
              return (
                <div key={n.node_key} onClick={() => onNodeClick(n.node_key!)}
                  title={connectMode ? (isSource ? '起点(再点取消)' : (connectFrom ? '点我作终点' : '点我作起点')) : undefined}
                  style={{ position: 'absolute', left: p.x, top: p.y, width: NODE_W, height: NODE_H,
                    border: `1.5px solid ${border}`,
                    background: bg, borderRadius: 8, padding: '6px 10px',
                    cursor: connectMode ? 'crosshair' : 'pointer', boxShadow: ring }}>
                  {isSource && <Tag color="success" style={{ position: 'absolute', top: -11, left: 6, transform: 'scale(0.82)', margin: 0 }}>起点</Tag>}
                  <Space size={4}><span style={{ color: meta.color }}>{meta.icon}</span>
                    <span style={{ fontWeight: 500, fontSize: 13 }}>{n.node_name}</span></Space>
                  <div style={{ fontSize: 11, color: '#86909c', marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    <Tag color={meta.color} style={{ transform: 'scale(0.8)', marginInlineEnd: 2 }}>{meta.label}</Tag>
                    {n.node_type === 'approval' ? (APPROVER_SOURCES.find((s) => s.value === n.approver_source)?.label) : (isSink ? '终点' : '')}
                  </div>
                  {isSink && <CheckCircleOutlined style={{ position: 'absolute', right: -22, top: NODE_H / 2 - 7, color: '#52c41a' }} />}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* 右:属性面板 */}
      <div style={{ flex: '0 0 280px', borderLeft: '1px solid #f0f0f0', paddingLeft: 16, alignSelf: 'stretch' }}>
        {selEdge != null && edges[selEdge] ? (
          <Space orientation="vertical" size={10} style={{ width: '100%' }}>
            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <Typography.Text strong>连线</Typography.Text>
              <Button size="small" type="text" danger icon={<DeleteOutlined />}
                onClick={() => { update(nodes, edges.filter((_, i) => i !== selEdge)); setSelEdge(null); }} />
            </Space>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {nodes.find((n) => n.node_key === edges[selEdge].source_node_key)?.node_name}
              {' → '}
              {nodes.find((n) => n.node_key === edges[selEdge].target_node_key)?.node_name}
            </Typography.Text>
            <Button size="small" onClick={() => setCondEdge(selEdge)}>
              {edges[selEdge].condition ? '编辑条件' : '设置条件(从条件节点出发时)'}
            </Button>
            {edges[selEdge].condition && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                条件:{(edges[selEdge].condition!.rules || []).map((r) => `${r.var} ${CMP_OPS.find((o) => o.value === r.cmp)?.label} ${r.value}`).join(` ${edges[selEdge].condition!.op} `)}
              </Typography.Text>
            )}
          </Space>
        ) : node ? (
          <Space orientation="vertical" size={10} style={{ width: '100%' }}>
            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <Typography.Text strong>{TYPE_META[node.node_type || 'approval']?.label}节点</Typography.Text>
              <Space size={4}>
                <Button size="small" icon={<NodeIndexOutlined />} onClick={() => startConnectFrom(node.node_key!)}>从此连线</Button>
                <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => removeNode(node.node_key!)} />
              </Space>
            </Space>
            <div><Typography.Text type="secondary" style={{ fontSize: 12 }}>节点名称</Typography.Text>
              <Input value={node.node_name} onChange={(e) => patchNode(node.node_key!, { node_name: e.target.value })} /></div>
            {node.node_type === 'approval' && (<>
              <div><Typography.Text type="secondary" style={{ fontSize: 12 }}>审批人来源</Typography.Text>
                <Select style={{ width: '100%' }} value={node.approver_source} options={APPROVER_SOURCES}
                  onChange={(v) => patchNode(node.node_key!, { approver_source: v, approver_value: [] })} /></div>
              {node.approver_source === 'role' && (
                <Select mode="multiple" style={{ width: '100%' }} placeholder="选择角色" options={ROLES}
                  value={node.approver_value} onChange={(v) => patchNode(node.node_key!, { approver_value: v })} />)}
              {node.approver_source === 'specified_user' && (
                <Select mode="multiple" style={{ width: '100%' }} showSearch optionFilterProp="label" placeholder="选择人员"
                  options={userOptions} value={node.approver_value} onChange={(v) => patchNode(node.node_key!, { approver_value: v })} />)}
              {needsValue(node.approver_source) && (
                <Select style={{ width: '100%' }} value={node.multi_mode} options={MULTI_MODES}
                  onChange={(v) => patchNode(node.node_key!, { multi_mode: v })} />)}
              <Select style={{ width: '100%' }} value={node.reject_strategy} options={REJECT_STRATEGIES}
                onChange={(v) => patchNode(node.node_key!, { reject_strategy: v })} />
            </>)}
            {node.node_type === 'condition' && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>条件节点:在它的出边上设置条件;必须留一条无条件「默认」出边兜底。</Typography.Text>)}
            {(node.node_type === 'parallel_fork' || node.node_type === 'parallel_join') && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>{node.node_type === 'parallel_fork' ? '并行分叉:多条出边同时进行。' : '并行合并:所有入边都到达后才继续。'}</Typography.Text>)}
          </Space>
        ) : (
          <Empty description="点节点 / 连线编辑属性" style={{ marginTop: 48 }} />
        )}
      </div>

      <ConditionModal open={condEdge != null} edge={condEdge != null ? edges[condEdge] : null}
        onCancel={() => setCondEdge(null)}
        onOk={(cond) => { if (condEdge != null) update(nodes, edges.map((e, i) => (i === condEdge ? { ...e, condition: cond } : e))); setCondEdge(null); }} />
    </div>
  );
}

function ConditionModal({ open, edge, onOk, onCancel }: {
  open: boolean; edge: FlowEdge | null;
  onOk: (cond: any) => void; onCancel: () => void;
}) {
  const [field, setField] = useState('amount');
  const [op, setOp] = useState('gt');
  const [val, setVal] = useState('');
  // 打开时载入这条边已有的条件(否则会显示默认值并在确定时把原条件覆盖掉)
  useEffect(() => {
    if (!open) return;
    const r = edge?.condition?.rules?.[0];
    setField(r?.var ?? 'amount');
    setOp(r?.cmp ?? 'gt');
    setVal(r?.value != null ? String(r.value) : '');
  }, [open, edge]);
  return (
    <Modal title="设置条件" open={open} onCancel={onCancel}
      onOk={() => onOk(field.trim() ? { op: 'and', rules: [{ var: field.trim(), cmp: op, value: val }] } : null)}
      okText="确定" cancelText="取消"
      footer={(_, { OkBtn, CancelBtn }) => (
        <Space>
          <Button danger onClick={() => onOk(null)}>清空(默认边)</Button>
          <CancelBtn /><OkBtn />
        </Space>
      )}>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
        对提交数据的物理字段求值(满足则走这条边);留一条无条件边作默认兜底。
      </Typography.Paragraph>
      <Space>
        <Input placeholder="字段(如 amount)" value={field} onChange={(e) => setField(e.target.value)} style={{ width: 140 }} />
        <Select value={op} onChange={setOp} options={CMP_OPS} style={{ width: 80 }} />
        <Input placeholder="值" value={val} onChange={(e) => setVal(e.target.value)} style={{ width: 120 }} />
      </Space>
    </Modal>
  );
}
