import { useEffect, useState } from 'react';
import {
  Card, Table, Tag, Space, Button, Input, Typography, Drawer, Form, Select,
  Switch, App, Popconfirm, Empty, Divider, Badge,
} from 'antd';
import {
  PlusOutlined, DeleteOutlined, ReloadOutlined, ArrowUpOutlined, ArrowDownOutlined,
  EditOutlined, ApartmentOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import {
  fetchApprovalFlows, fetchApprovalFlow, createApprovalFlow, updateApprovalFlow,
  deleteApprovalFlow, fetchUsers,
} from '../../api';
import type { ApprovalFlow, FlowNode, UserLite } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const BIZ_TYPES = [
  { value: 'fill_writeback', label: '填报回写审批' },
  { value: 'fill_revise', label: '填报修订审批' },
  { value: 'ops_writeback', label: '运维回写审批' },
  { value: 'generic', label: '通用审批' },
];
const bizLabel = (v: string) => BIZ_TYPES.find((b) => b.value === v)?.label ?? v;
const APPROVER_SOURCES = [
  { value: 'dept_leader', label: '部门负责人' },
  { value: 'role', label: '按平台角色' },
  { value: 'specified_user', label: '指定人员' },
  { value: 'initiator', label: '发起人本人' },
];
const ROLES = [
  { value: 'superadmin', label: '超级管理员' },
  { value: 'admin', label: '管理员' },
  { value: 'operator', label: '运维' },
  { value: 'filler', label: '填报员' },
  { value: 'viewer', label: '查看者' },
];
const MULTI_MODES = [{ value: 'any', label: '或签（一人通过即可）' }, { value: 'all', label: '会签（需全部通过）' }];
const REJECT_STRATEGIES = [{ value: 'to_initiator', label: '退回发起人' }, { value: 'to_prev', label: '退回上一节点' }];

const newNode = (): FlowNode => ({ _key: crypto.randomUUID(), node_name: '', approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' });
const needsValue = (src: string) => src === 'role' || src === 'specified_user';

export default function ApprovalFlowList() {
  const { message } = App.useApp();
  const [flows, setFlows] = useState<ApprovalFlow[]>([]);
  const [users, setUsers] = useState<UserLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [nodes, setNodes] = useState<FlowNode[]>([]);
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

  const userOptions = users.map((u) => ({ value: String(u.id), label: `${u.display_name || u.username}（${u.username}）` }));

  const openCreate = () => {
    setEditingId(null);
    form.resetFields();
    form.setFieldsValue({ biz_type: 'fill_writeback', is_default: false, status: true });
    setNodes([newNode()]);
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
      setNodes(flow.nodes && flow.nodes.length ? flow.nodes.map((n) => ({ ...n, _key: crypto.randomUUID() })) : [newNode()]);
      setDrawerOpen(true);
    } catch (e) { message.error(errText(e)); }
  };

  const setNode = (idx: number, patch: Partial<FlowNode>) =>
    setNodes((prev) => prev.map((n, i) => (i === idx ? { ...n, ...patch } : n)));
  const moveNode = (idx: number, dir: -1 | 1) =>
    setNodes((prev) => {
      const next = [...prev]; const j = idx + dir;
      if (j < 0 || j >= next.length) return prev;
      [next[idx], next[j]] = [next[j], next[idx]];
      return next;
    });
  const removeNode = (idx: number) => setNodes((prev) => prev.filter((_, i) => i !== idx));

  const doSave = () => {
    form.validateFields().then(async (vals) => {
      if (!nodes.length) { message.error('审批流至少需要一个审批节点'); return; }
      for (const n of nodes) {
        if (!n.node_name.trim()) { message.error('每个审批节点都要有名称'); return; }
        if (needsValue(n.approver_source) && !n.approver_value.length) {
          message.error(`节点「${n.node_name}」需要指定审批人`); return;
        }
      }
      const payload = {
        flow_name: vals.flow_name,
        biz_type: vals.biz_type,
        is_default: vals.is_default ? 1 : 0,
        status: vals.status ? 'enabled' : 'disabled',
        remark: vals.remark || null,
        nodes: nodes.map((n) => ({
          node_name: n.node_name.trim(),
          approver_source: n.approver_source,
          approver_value: needsValue(n.approver_source) ? n.approver_value : [],
          multi_mode: n.multi_mode,
          reject_strategy: n.reject_strategy,
        })),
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
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>定义线性多级审批流;审批人可取「部门负责人」(来自组织架构)、平台角色或指定人员。运行时引擎为下一步(P2.2)。</Typography.Text>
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

        <Divider titlePlacement="start">审批节点（自上而下依次审批）</Divider>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {nodes.map((n, idx) => (
            <Card key={n._key ?? idx} size="small" styles={{ body: { padding: 12 } }}
              title={<Space><ApartmentOutlined /><span>第 {idx + 1} 级</span></Space>}
              extra={<Space size={2}>
                <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={idx === 0} onClick={() => moveNode(idx, -1)} />
                <Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={idx === nodes.length - 1} onClick={() => moveNode(idx, 1)} />
                <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={nodes.length === 1} onClick={() => removeNode(idx)} />
              </Space>}>
              <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                <Input value={n.node_name} placeholder="节点名称,如:部门负责人审批" onChange={(e) => setNode(idx, { node_name: e.target.value })} />
                <Space wrap>
                  <Select style={{ width: 160 }} value={n.approver_source} options={APPROVER_SOURCES}
                    onChange={(v) => setNode(idx, { approver_source: v, approver_value: [] })} />
                  {n.approver_source === 'role' && (
                    <Select mode="multiple" style={{ minWidth: 220 }} placeholder="选择角色" options={ROLES}
                      value={n.approver_value} onChange={(v) => setNode(idx, { approver_value: v })} />
                  )}
                  {n.approver_source === 'specified_user' && (
                    <Select mode="multiple" style={{ minWidth: 220 }} placeholder="选择人员" showSearch optionFilterProp="label" options={userOptions}
                      value={n.approver_value} onChange={(v) => setNode(idx, { approver_value: v })} />
                  )}
                </Space>
                <Space wrap>
                  {needsValue(n.approver_source) && (
                    <Select style={{ width: 210 }} value={n.multi_mode} options={MULTI_MODES} onChange={(v) => setNode(idx, { multi_mode: v })} />
                  )}
                  <Select style={{ width: 170 }} value={n.reject_strategy} options={REJECT_STRATEGIES} onChange={(v) => setNode(idx, { reject_strategy: v })} />
                </Space>
              </Space>
            </Card>
          ))}
          <Button type="dashed" icon={<PlusOutlined />} block onClick={() => setNodes((prev) => [...prev, newNode()])}>添加审批节点</Button>
        </Space>
      </Drawer>
    </Card>
  );
}
