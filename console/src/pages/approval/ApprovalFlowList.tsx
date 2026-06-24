import { useEffect, useRef, useState } from 'react';
import { Card, Table, Tag, Space, Button, Typography, App, Popconfirm, Empty, Badge, Tabs } from 'antd';
import { PlusOutlined, DeleteOutlined, ReloadOutlined, EditOutlined, ApartmentOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchApprovalFlows, deleteApprovalFlow, fetchUsers } from '../../api';
import type { ApprovalFlow, UserLite } from '../../api/types';
import FlowEditorPane from './FlowEditorPane';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const BIZ_TYPES = [
  { value: 'fill_writeback', label: '填报回写审批' },
  { value: 'fill_revise', label: '填报修订审批' },
  { value: 'ops_writeback', label: '运维回写审批' },
  { value: 'generic', label: '通用审批' },
];
const bizLabel = (v: string) => BIZ_TYPES.find((b) => b.value === v)?.label ?? v;

const LIST_KEY = '__list__';
interface EditorTab { key: string; flowId: number | null; title: string }

export default function ApprovalFlowList() {
  const { message, modal } = App.useApp();
  const [flows, setFlows] = useState<ApprovalFlow[]>([]);
  const [users, setUsers] = useState<UserLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [tabs, setTabs] = useState<EditorTab[]>([]);
  const [active, setActive] = useState<string>(LIST_KEY);
  const [dirtyMap, setDirtyMap] = useState<Record<string, boolean>>({});
  const seq = useRef(0);
  const newNo = useRef(0);

  const load = () => {
    setLoading(true);
    Promise.all([fetchApprovalFlows(), fetchUsers().catch(() => [] as UserLite[])])
      .then(([f, u]) => { setFlows(f); setUsers(u); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  // 打开/聚焦一个编辑页签。flow=null → 新建。已开同一条流则直接切过去(不重复开)。
  const openEditor = (flow?: ApprovalFlow) => {
    if (flow) {
      const exist = tabs.find((t) => t.flowId === flow.id);
      if (exist) { setActive(exist.key); return; }
    }
    const key = `t${++seq.current}`;
    const title = flow?.flow_name ?? `新建流程 ${++newNo.current}`;
    setTabs((ts) => [...ts, { key, flowId: flow?.id ?? null, title }]);
    setActive(key);
  };

  const removeTab = (key: string) => {
    setTabs((ts) => {
      const idx = ts.findIndex((t) => t.key === key);
      const next = ts.filter((t) => t.key !== key);
      if (active === key) setActive(next[idx - 1]?.key ?? next[idx]?.key ?? LIST_KEY);
      return next;
    });
    setDirtyMap((m) => { const n = { ...m }; delete n[key]; return n; });
  };

  const closeTab = (key: string) => {
    if (dirtyMap[key]) {
      modal.confirm({
        title: '关闭未保存的流程?',
        content: '该页签有未保存的改动,关闭后将丢失。',
        okText: '丢弃并关闭', okButtonProps: { danger: true }, cancelText: '继续编辑',
        onOk: () => removeTab(key),
      });
    } else removeTab(key);
  };

  // 某页签保存成功:绑定/更新它的 flowId+标题(新建→已存,后续 openEditor 可去重),并刷新列表
  const onPaneSaved = (key: string, saved: ApprovalFlow) => {
    setTabs((ts) => ts.map((t) => (t.key === key ? { ...t, flowId: saved.id, title: saved.flow_name } : t)));
    load();
  };

  const doDelete = async (id: number) => {
    try {
      await deleteApprovalFlow(id);
      message.success('已删除');
      setTabs((ts) => ts.filter((t) => t.flowId !== id));  // 顺手关掉它的编辑页签
      load();
    } catch (e) { message.error(errText(e)); }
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
          <Button size="small" type="link" icon={<EditOutlined />} onClick={() => openEditor(r)}>编辑</Button>
          <Popconfirm title="删除该审批流?" onConfirm={() => doDelete(r.id)} okText="删除" cancelText="取消" okButtonProps={{ danger: true }}>
            <Button size="small" type="link" danger icon={<DeleteOutlined />}>删除</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const listPanel = (
    <>
      <Space style={{ marginBottom: 12, width: '100%', justifyContent: 'space-between' }} wrap>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          可视化编排审批流:审批 / 会签 / 条件分支 / 并行;审批人取「部门负责人」(组织架构)、平台角色或指定人员。点「编辑」在新页签里打开,可同时编排多条流、随时切换。
        </Typography.Text>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load} />
          <Button type="primary" icon={<PlusOutlined />} onClick={() => openEditor()}>新建审批流</Button>
        </Space>
      </Space>
      <Table rowKey="id" loading={loading} dataSource={flows} columns={columns} size="middle"
        pagination={{ pageSize: 10 }}
        onRow={(r) => ({ onDoubleClick: () => openEditor(r), style: { cursor: 'pointer' } })}
        locale={{ emptyText: <Empty description="暂无审批流,点击「新建审批流」" /> }} />
    </>
  );

  const items = [
    { key: LIST_KEY, label: <span><ApartmentOutlined /> 流程列表</span>, closable: false, children: listPanel },
    ...tabs.map((t) => ({
      key: t.key, closable: true,
      label: (
        <span>{dirtyMap[t.key] && <Badge color="#fa8c16" style={{ marginInlineEnd: 6 }} />}{t.title}</span>
      ),
      children: (
        <FlowEditorPane flowId={t.flowId} users={users}
          onSaved={(f) => onPaneSaved(t.key, f)}
          onDirtyChange={(d) => setDirtyMap((m) => ({ ...m, [t.key]: d }))} />
      ),
    })),
  ];

  return (
    <Card styles={{ body: { paddingTop: 8 } }}>
      <Typography.Text strong style={{ fontSize: 15 }}>审批流程</Typography.Text>
      <Tabs type="editable-card" hideAdd activeKey={active} onChange={setActive} items={items}
        onEdit={(targetKey, action) => { if (action === 'remove' && typeof targetKey === 'string') closeTab(targetKey); }}
        style={{ marginTop: 4 }} />
    </Card>
  );
}
