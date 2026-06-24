import { useEffect, useState } from 'react';
import { Card, Table, Button, Tag, Space, Badge, Typography, App, Tooltip, Popconfirm } from 'antd';
import {
  PlusOutlined, ApiOutlined, ThunderboltOutlined, EditOutlined, DeleteOutlined, ReloadOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { fetchDatasources, testExistingDatasource, deleteDatasource } from '../../api';
import type { Datasource } from '../../api/types';
import { CapabilityGate } from '../../capability';
import DatasourceFormModal from './DatasourceFormModal';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const DB_LABEL: Record<string, string> = {
  mysql: 'MySQL', postgresql: 'PostgreSQL', sqlserver: 'SQL Server',
  oracle: 'Oracle', dm: '达梦', kingbase: '金仓', sqlite: 'SQLite',
};

export default function DatasourceList() {
  const { currentProjectId } = useProject();
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [rows, setRows] = useState<Datasource[] | null>(null);
  const [modal, setModal] = useState<{ open: boolean; editing: Datasource | null }>({ open: false, editing: null });

  const load = () => {
    if (!currentProjectId) return;
    setRows(null);
    fetchDatasources(currentProjectId).then(setRows);
  };
  useEffect(load, [currentProjectId]);

  const upsert = (ds: Datasource) => setRows((prev) => {
    const list = prev ?? [];
    return list.some((d) => d.id === ds.id) ? list.map((d) => (d.id === ds.id ? ds : d)) : [ds, ...list];
  });

  const testConn = async (r: Datasource) => {
    const hide = message.loading(`测试「${r.datasource_name}」连接…`, 0);
    try {
      const res = await testExistingDatasource(r.id);
      const st: Datasource['last_test_status'] = res.success ? 'success' : 'fail';
      setRows((prev) => (prev ?? []).map((d) => (d.id === r.id ? { ...d, online: res.success, last_test_status: st, last_test_at: '刚刚' } : d)));
      hide();
      res.success ? message.success(res.message || '连接正常') : message.error(res.message || '连接失败');
    } catch (e) {
      hide();
      message.error(errText(e));
    }
  };

  const remove = async (r: Datasource) => {
    try {
      // 有纳管表时级联软删,兑现 Popconfirm 里"一并解除"的提示。
      const { deleted_tables } = await deleteDatasource(r.id, r.managed_count > 0);
      setRows((prev) => (prev ?? []).filter((d) => d.id !== r.id));
      message.success(`已删除「${r.datasource_name}」${deleted_tables ? `,并解除 ${deleted_tables} 张纳管表` : ''}`);
    } catch (e) {
      message.error(errText(e));
    }
  };

  const columns: ColumnsType<Datasource> = [
    {
      title: '数据源', dataIndex: 'datasource_name',
      render: (v, r) => (
        <Space>
          <Badge status={r.online ? 'success' : 'error'} />
          <span style={{ fontWeight: 500 }}>{v}</span>
        </Space>
      ),
    },
    { title: '类型', dataIndex: 'db_type', render: (v) => <Tag>{DB_LABEL[v] ?? v}</Tag> },
    { title: '地址', render: (_, r) => <Typography.Text type="secondary">{r.host}:{r.port}/{r.database_name}</Typography.Text> },
    { title: '纳管表', dataIndex: 'managed_count', width: 90, render: (v) => <Tag color="blue">{v}</Tag> },
    {
      title: '最近连接', dataIndex: 'last_test_status', width: 130,
      render: (v, r) => v === 'success'
        ? <Tooltip title={r.last_test_at}><Tag color="green">正常</Tag></Tooltip>
        : v === 'fail' ? <Tooltip title={r.last_test_at}><Tag color="red">失败</Tag></Tooltip>
          : <Tag>未测</Tag>,
    },
    {
      title: '操作', key: 'op', width: 300,
      render: (_, r) => (
        <Space size={4}>
          <CapabilityGate cap="cap.datasource.test">
            <Button size="small" icon={<ThunderboltOutlined />} onClick={() => testConn(r)}>测试</Button>
          </CapabilityGate>
          <Tooltip title="到库表纳管,预选本数据源批量纳管表">
            <Button size="small" type="primary" ghost icon={<ApiOutlined />} onClick={() => navigate(`/data/tables?onboard_ds=${r.id}`)}>初始化</Button>
          </Tooltip>
          <Button size="small" icon={<EditOutlined />} onClick={() => setModal({ open: true, editing: r })}>编辑</Button>
          <Popconfirm
            title="删除该数据源?"
            description={r.managed_count > 0 ? `该源下有 ${r.managed_count} 张纳管表,将一并解除` : undefined}
            okText="删除" cancelText="取消" okButtonProps={{ danger: true }}
            onConfirm={() => remove(r)}
          >
            <Button size="small" danger icon={<DeleteOutlined />}>删除</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title={<Space><Typography.Text strong>数据源</Typography.Text><Typography.Text type="secondary" style={{ fontSize: 12 }}>一个项目可接入多个数据源</Typography.Text></Space>}
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setModal({ open: true, editing: null })}>新建数据源</Button>
        </Space>
      }
    >
      <Table rowKey="id" loading={!rows} dataSource={rows ?? []} columns={columns} pagination={false} scroll={{ x: 'max-content' }} />
      <DatasourceFormModal
        open={modal.open}
        editing={modal.editing}
        onClose={() => setModal({ open: false, editing: null })}
        onSave={upsert}
      />
    </Card>
  );
}
