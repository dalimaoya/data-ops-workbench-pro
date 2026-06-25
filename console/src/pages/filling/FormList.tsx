import { useEffect, useState } from 'react';
import { App, Card, Table, Tag, Space, Button, Typography, Dropdown } from 'antd';
import { PlusOutlined, EditOutlined, ProfileOutlined, ReloadOutlined, FormOutlined, MoreOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { useFillTabs } from '../../context/FillTabsContext';
import { fetchForms, fetchTables, fetchDatasources, archiveForm, deleteForm } from '../../api';
import type { FormItem, ManagedTable, Datasource } from '../../api/types';
import FormCreateModal from './FormCreateModal';
import { ErrorBlock } from '../../components/ErrorBlock';
import { EmptyWithGuide } from '../../components/EmptyWithGuide';
import { errText } from '../../utils/err';

const STORAGE: Record<string, { label: string; color: string }> = {
  managed: { label: '回写业务表', color: 'blue' },
  collect: { label: '平台采集', color: 'cyan' },
  create: { label: '新建表', color: 'geekblue' },
};
const SUBMIT: Record<string, string> = {
  review_writeback: '审核后回写', direct: '直接回写', draft_only: '仅草稿',
};

export default function FormList() {
  const { message, modal } = App.useApp();
  const { currentProjectId } = useProject();
  const { openForm } = useFillTabs();
  const navigate = useNavigate();
  const [rows, setRows] = useState<FormItem[] | null>(null);
  const [tables, setTables] = useState<ManagedTable[]>([]);
  const [datasources, setDatasources] = useState<Datasource[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = () => {
    if (!currentProjectId) return;
    setRows(null); setErr(null);
    fetchForms(currentProjectId).then(setRows).catch((e) => setErr(errText(e, '加载失败')));
    fetchTables(currentProjectId).then(setTables);
    fetchDatasources(currentProjectId).then(setDatasources);
  };
  useEffect(load, [currentProjectId]);

  const doArchive = (r: FormItem, archived: boolean) => {
    const run = async () => {
      try { await archiveForm(r.id, archived); message.success(archived ? '已停用' : '已恢复'); load(); }
      catch (e) { message.error(errText(e)); }
    };
    if (archived) {
      modal.confirm({
        title: `停用「${r.form_name}」?`, icon: null,
        content: '停用后从填报入口隐藏,数据与历史保留、可随时恢复。',
        okText: '停用', cancelText: '取消', onOk: run,
      });
    } else run();
  };
  const doDelete = (r: FormItem) => {
    modal.confirm({
      title: `删除「${r.form_name}」?`, icon: null,
      content: '仅当该表单无任何提交时可彻底删除;已有提交请改用「停用」。',
      okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => {
        try { const res = await deleteForm(r.id); message.success(`已删除「${res.form_name}」`); load(); }
        catch (e) { message.error(errText(e)); }
      },
    });
  };

  const columns: ColumnsType<FormItem> = [
    { title: '表单', dataIndex: 'form_name', render: (v, r) => (<Space orientation="vertical" size={0}><span style={{ fontWeight: 500 }}>{v}</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.form_code} · {r.table_alias}</Typography.Text></Space>) },
    { title: '落点', dataIndex: 'storage_mode', width: 120, render: (v) => <Tag color={STORAGE[v]?.color}>{STORAGE[v]?.label}</Tag> },
    { title: '模式', key: 'mode', width: 150, render: (_, r) => <Space size={4}>{r.design_mode === 'designer' ? <Tag color="purple">设计器</Tag> : <Tag>schema</Tag>}{r.multi_row_enabled ? <Tag color="green">台账</Tag> : <Tag>单据</Tag>}</Space> },
    { title: '提交方式', dataIndex: 'submit_mode', width: 120, render: (v) => <Typography.Text>{SUBMIT[v]}</Typography.Text> },
    { title: '提交数', dataIndex: 'submission_total', width: 80 },
    { title: '状态', dataIndex: 'status', width: 90, render: (v) => (v === 'archived' ? <Tag>已停用</Tag> : v === 'published' ? <Tag color="green">已发布</Tag> : <Tag>草稿</Tag>) },
    {
      title: '操作', key: 'op', width: 270,
      render: (_, r) => (
        <Space size={4}>
          <Button size="small" icon={<EditOutlined />} onClick={() => navigate(`/filling/forms/${r.id}/design`, { state: { form: r } })}>设计</Button>
          <Button size="small" type="primary" ghost icon={<FormOutlined />} onClick={() => { openForm(r); navigate('/filling/workbench'); }}>填报</Button>
          <Button size="small" icon={<ProfileOutlined />} onClick={() => navigate('/filling/records')}>记录</Button>
          <Dropdown
            menu={{
              items: [
                r.status === 'archived' ? { key: 'restore', label: '恢复' } : { key: 'archive', label: '停用' },
                { key: 'delete', label: '删除', danger: true },
              ],
              onClick: ({ key }) => { if (key === 'delete') doDelete(r); else doArchive(r, key === 'archive'); },
            }}
          >
            <Button size="small" icon={<MoreOutlined />} />
          </Dropdown>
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
      <FormCreateModal open={createOpen} tables={tables} datasources={datasources} onClose={() => setCreateOpen(false)} onCreated={load} />
    </Card>
  );
}
