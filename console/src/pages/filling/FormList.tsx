import { useEffect, useState } from 'react';
import { Card, Table, Tag, Space, Button, Typography } from 'antd';
import { PlusOutlined, EditOutlined, ProfileOutlined, ReloadOutlined, FormOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { useFillTabs } from '../../context/FillTabsContext';
import { fetchForms, fetchTables, fetchDatasources } from '../../api';
import type { FormItem, ManagedTable, Datasource } from '../../api/types';
import FormDesignerDrawer from './FormDesignerDrawer';
import FormCreateModal from './FormCreateModal';
import { ErrorBlock } from '../../components/ErrorBlock';
import { EmptyWithGuide } from '../../components/EmptyWithGuide';

const STORAGE: Record<string, { label: string; color: string }> = {
  managed: { label: '回写业务表', color: 'blue' },
  collect: { label: '平台采集', color: 'cyan' },
  create: { label: '新建表', color: 'geekblue' },
};
const SUBMIT: Record<string, string> = {
  review_writeback: '审核后回写', direct: '直接回写', draft_only: '仅草稿',
};

export default function FormList() {
  const { currentProjectId } = useProject();
  const { openForm } = useFillTabs();
  const navigate = useNavigate();
  const [rows, setRows] = useState<FormItem[] | null>(null);
  const [designForm, setDesignForm] = useState<FormItem | null>(null);
  const [tables, setTables] = useState<ManagedTable[]>([]);
  const [datasources, setDatasources] = useState<Datasource[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = () => {
    if (!currentProjectId) return;
    setRows(null); setErr(null);
    fetchForms(currentProjectId).then(setRows).catch((e) => setErr(e?.response?.data?.detail || e?.message || '加载失败'));
    fetchTables(currentProjectId).then(setTables);
    fetchDatasources(currentProjectId).then(setDatasources);
  };
  useEffect(load, [currentProjectId]);

  const columns: ColumnsType<FormItem> = [
    { title: '表单', dataIndex: 'form_name', render: (v, r) => (<Space orientation="vertical" size={0}><span style={{ fontWeight: 500 }}>{v}</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.form_code} · {r.table_alias}</Typography.Text></Space>) },
    { title: '落点', dataIndex: 'storage_mode', width: 120, render: (v) => <Tag color={STORAGE[v]?.color}>{STORAGE[v]?.label}</Tag> },
    { title: '模式', key: 'mode', width: 150, render: (_, r) => <Space size={4}>{r.design_mode === 'designer' ? <Tag color="purple">设计器</Tag> : <Tag>schema</Tag>}{r.multi_row_enabled ? <Tag color="green">台账</Tag> : <Tag>单据</Tag>}</Space> },
    { title: '提交方式', dataIndex: 'submit_mode', width: 120, render: (v) => <Typography.Text>{SUBMIT[v]}</Typography.Text> },
    { title: '提交数', dataIndex: 'submission_total', width: 80 },
    { title: '状态', dataIndex: 'status', width: 90, render: (v) => <Tag color={v === 'published' ? 'green' : 'default'}>{v === 'published' ? '已发布' : '草稿'}</Tag> },
    {
      title: '操作', key: 'op', width: 230,
      render: (_, r) => (
        <Space size={4}>
          <Button size="small" icon={<EditOutlined />} onClick={() => setDesignForm(r)}>设计</Button>
          <Button size="small" type="primary" ghost icon={<FormOutlined />} onClick={() => { openForm(r); navigate('/filling/workbench'); }}>填报</Button>
          <Button size="small" icon={<ProfileOutlined />} onClick={() => navigate('/filling/records')}>记录</Button>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title={<Space><Typography.Text strong>表单</Typography.Text><Typography.Text type="secondary" style={{ fontSize: 12 }}>表单设计 · 三落点 · 单/多行</Typography.Text></Space>}
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新建表单</Button>
        </Space>
      }
    >
      {err
        ? <ErrorBlock error={err} onRetry={load} variant="card" />
        : rows && rows.length === 0
          ? <EmptyWithGuide title="还没有表单" description="点右上角「新建表单」,选好数据落点即可创建第一张填报表单。" />
          : <Table rowKey="id" loading={!rows} dataSource={rows ?? []} columns={columns} pagination={false} scroll={{ x: 'max-content' }} />}
      <FormDesignerDrawer open={!!designForm} form={designForm} onClose={() => setDesignForm(null)} />
      <FormCreateModal open={createOpen} tables={tables} datasources={datasources} onClose={() => setCreateOpen(false)} onCreated={load} />
    </Card>
  );
}
