import { useEffect, useState } from 'react';
import {
  Card, Table, Tag, Space, Button, Input, Typography, Drawer, Form, Select,
  Switch, App, Popconfirm, Empty, Divider, Badge,
} from 'antd';
import { PlusOutlined, DeleteOutlined, ReloadOutlined, EditOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import {
  fetchApprovalFlows, fetchApprovalFlow, createApprovalFlow, updateApprovalFlow,
  deleteApprovalFlow, fetchUsers,
} from '../../api';
import type { ApprovalFlow, FlowNode, FlowEdge, UserLite } from '../../api/types';
import FlowDesignerCanvas from './FlowDesignerCanvas';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const BIZ_TYPES = [
  { value: 'fill_writeback', label: '填报回写审批' },
  { value: 'fill_revise', label: '填报修订审批' },
  { value: 'ops_writeback', label: '运维回写审批' },
  { value: 'generic', label: '通用审批' },
];
const bizLabel = (v: string) => BIZ_TYPES.find((b) => b.value === v)?.label ?? v;

let _nk = 0;
const mkKey = () => `n${Date.now().toString(36)}${(_nk++).toString(36)}`;
const newNode = (): FlowNode => ({ node_key: mkKey(), node_type: 'approval', node_name: '初审', approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' });
const needsValue = (src: string) => src === 'role' || src === 'specified_user';

// 把后端返回的(可能仅线性的)流装载为图:补 node_key、无边时合成线性链
function loadGraph(flow: ApprovalFlow): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const src = flow.nodes && flow.nodes.length ? flow.nodes : [];
  const nodes: FlowNode[] = src.map((n, i) => ({
    ...n, node_key: n.node_key || `n${i}`, node_type: n.node_type || 'approval',
  }));
  let edges: FlowEdge[] = (flow.edges || []).map((e) => ({ ...e, condition: e.condition ?? null }));
  if (!edges.length && nodes.length > 1) {
    edges = nodes.slice(0, -1).map((n, i) => ({ source_node_key: n.node_key!, target_node_key: nodes[i + 1].node_key!, condition: null, sort_no: i }));
  }
  return { nodes: nodes.length ? nodes : [newNode()], edges };
}

export default function ApprovalFlowList() {
  const { message } = App.useApp();
  const [flows, setFlows] = useState<ApprovalFlow[]>([]);
  const [users, setUsers] = useState<UserLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [nodes, setNodes] = useState<FlowNode[]>([]);
  const [edges, setEdges] = useState<FlowEdge[]>([]);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const load = () => {
    setLoading(true);
    Promise.all([fetchApprovalFlows(), fetchUsers().catch(() => [] as UserLite[])])
      .then(([f, u]) => { setFlows(f); setUsers(u); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  const openCreate = () => {
    setEditingId(null);
    form.resetFields();
    form.setFieldsValue({ biz_type: 'fill_writeback', is_default: false, status: true });
    setNodes([newNode()]); setEdges([]);
    setDrawerOpen(true);
  };

  const openEdit = async (id: number) => {
    try {
      const flow = await fetchApprovalFlow(id);
      setEditingId(id);
      form.setFieldsValue({
        flow_name: flow.flow_name, biz_type: flow.biz_type,
        is_default: flow.is_default === 1, status: flow.status === 'enabled',
        remark: flow.remark ?? undefined,
      });
      const g = loadGraph(flow);
      setNodes(g.nodes); setEdges(g.edges);
      setDrawerOpen(true);
    } catch (e) { message.error(errText(e)); }
  };

  const doSave = () => {
    form.validateFields().then(async (vals) => {
      const approvals = nodes.filter((n) => (n.node_type || 'approval') === 'approval');
      if (!approvals.length) { message.error('审批流至少需要一个审批节点'); return; }
      for (const n of nodes) {
        if (!n.node_name.trim()) { message.error('每个节点都要有名称'); return; }
        if ((n.node_type || 'approval') === 'approval' && needsValue(n.approver_source) && !n.approver_value.length) {
          message.error(`节点「${n.node_name}」需要指定审批人`); return;
        }
      }
      // 条件节点必须留一条无条件默认出边
      for (const n of nodes.filter((x) => x.node_type === 'condition')) {
        const outs = edges.filter((e) => e.source_node_key === n.node_key);
        if (!outs.some((e) => !e.condition)) { message.error(`条件节点「${n.node_name}」需要一条无条件的默认出边`); return; }
      }
      const payload: any = {
        flow_name: vals.flow_name,
        biz_type: vals.biz_type,
        is_default: vals.is_default ? 1 : 0,
        status: vals.status ? 'enabled' : 'disabled',
        remark: vals.remark || null,
        nodes: nodes.map((n) => ({
          node_key: n.node_key,
          node_type: n.node_type || 'approval',
          node_name: n.node_name.trim(),
          approver_source: n.approver_source,
          approver_value: needsValue(n.approver_source) ? n.approver_value : [],
          multi_mode: n.multi_mode,
          reject_strategy: n.reject_strategy,
        })),
        // 有连线就显式发边(引擎按边的拓扑推进);单节点无边走后端线性路径(向后兼容)
        edges: edges.length ? edges.map((e, i) => ({
          source_node_key: e.source_node_key, target_node_key: e.target_node_key,
          condition: e.condition || null, sort_no: e.sort_no ?? i,
        })) : null,
      };
      setSaving(true);
      try {
        if (editingId == null) { await createApprovalFlow(payload); message.success('已新建审批流'); }
        else { await updateApprovalFlow(editingId, payload); message.success('已保存'); }
        setDrawerOpen(false);
        load();
      } catch (e) { message.error(errText(e)); }
      finally { setSaving(false); }
    });
  };

  const doDelete = async (id: number) => {
    try { await deleteApprovalFlow(id); message.success('已删除'); load(); }
    catch (e) { message.error(errText(e)); }
  };

  const columns: ColumnsType<ApprovalFlow> = [
    { title: '流程名称', dataIndex: 'flow_name', render: (v, r) => (<Space>{v}{r.is_default === 1 && <Tag color="gold">默认</Tag>}</Space>) },
    { title: '业务类型', dataIndex: 'biz_type', width: 150, render: (v) => <Tag color="blue">{bizLabel(v)}</Tag> },
    { title: '审批级数', dataIndex: 'node_count', width: 100, render: (v) => <Badge count={v} showZero color="#1677ff" /> },
    { title: '状态', dataIndex: 'status', width: 90, render: (v) => v === 'enabled' ? <Tag color="green">启用</Tag> : <Tag>停用</Tag> },
    {
      title: '操作', key: 'op', width: 140,
      render: (_, r) => (
        <Space size={4}>
          <Button size="small" type="link" icon={<EditOutlined />} onClick={() => openEdit(r.id)}>编辑</Button>
          <Popconfirm title="删除该审批流?" onConfirm={() => doDelete(r.id)} okText="删除" cancelText="取消" okButtonProps={{ danger: true }}>
            <Button size="small" type="link" danger icon={<DeleteOutlined />}>删除</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card>
      <Space style={{ marginBottom: 12, width: '100%', justifyContent: 'space-between' }} wrap>
        <Space orientation="vertical" size={0}>
          <Typography.Text strong style={{ fontSize: 15 }}>审批流程</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>可视化编排审批流:审批 / 会签 / 条件分支 / 并行;审批人取「部门负责人」(组织架构)、平台角色或指定人员。提交时即生成运行实例。</Typography.Text>
        </Space>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load} />
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建审批流</Button>
        </Space>
      </Space>
      <Table rowKey="id" loading={loading} dataSource={flows} columns={columns} size="middle"
        pagination={{ pageSize: 10 }} locale={{ emptyText: <Empty description="暂无审批流,点击「新建审批流」" /> }} />

      <Drawer title={editingId == null ? '新建审批流' : '编辑审批流'} open={drawerOpen} size="large" forceRender
        onClose={() => setDrawerOpen(false)}
        extra={<Space><Button onClick={() => setDrawerOpen(false)}>取消</Button><Button type="primary" loading={saving} onClick={doSave}>保存</Button></Space>}>
        <Form form={form} layout="vertical">
          <Form.Item label="流程名称" name="flow_name" rules={[{ required: true, message: '请输入流程名称' }]}>
            <Input placeholder="如:填报回写两级审批" />
          </Form.Item>
          <Space size={16} wrap>
            <Form.Item label="业务类型" name="biz_type" rules={[{ required: true }]} style={{ minWidth: 200 }}>
              <Select options={BIZ_TYPES} />
            </Form.Item>
            <Form.Item label="设为该类型默认流" name="is_default" valuePropName="checked">
              <Switch checkedChildren="默认" unCheckedChildren="非默认" />
            </Form.Item>
            <Form.Item label="状态" name="status" valuePropName="checked">
              <Switch checkedChildren="启用" unCheckedChildren="停用" />
            </Form.Item>
          </Space>
          <Form.Item label="备注" name="remark"><Input.TextArea rows={1} placeholder="可选" allowClear /></Form.Item>
        </Form>

        <Divider titlePlacement="start">审批流程图（支持会签 / 条件分支 / 并行）</Divider>
        <FlowDesignerCanvas
          nodes={nodes}
          edges={edges}
          users={users}
          onChange={(n, e) => { setNodes(n); setEdges(e); }}
        />
      </Drawer>
    </Card>
  );
}
