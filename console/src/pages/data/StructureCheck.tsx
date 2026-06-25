import { useEffect, useMemo, useState } from 'react';
import { Card, Table, Tag, Space, Button, Select, Input, Typography, App, Drawer, Statistic, Row, Col, Empty } from 'antd';
import { ReloadOutlined, DiffOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useProject } from '../../context/ProjectContext';
import { fetchTables, fetchStructureDiff } from '../../api';
import type { ManagedTable, StructureDiff } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';
const STATUS: Record<string, { label: string; color: string }> = {
  normal: { label: '正常', color: 'green' },
  changed: { label: '已变更', color: 'gold' },
  error: { label: '巡检异常', color: 'red' },
};

export default function StructureCheck() {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const [tables, setTables] = useState<ManagedTable[] | null>(null);
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [kw, setKw] = useState('');
  const [target, setTarget] = useState<ManagedTable | null>(null);

  const load = () => {
    if (!currentProjectId) return;
    setTables(null);
    fetchTables(currentProjectId).then(setTables).catch((e) => message.error(errText(e)));
  };
  useEffect(load, [currentProjectId]);

  const filtered = useMemo(() => {
    let r = tables ?? [];
    if (statusFilter) r = r.filter((t) => t.structure_check_status === statusFilter);
    if (kw.trim()) {
      const k = kw.trim().toLowerCase();
      r = r.filter((t) => t.table_name.toLowerCase().includes(k) || (t.table_alias || '').toLowerCase().includes(k));
    }
    return r;
  }, [tables, statusFilter, kw]);

  const columns: ColumnsType<ManagedTable> = [
    { title: '表', dataIndex: 'table_alias', render: (v, r) => (
      <Space orientation="vertical" size={0}><span>{v || r.table_name}</span>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.table_name} · {r.datasource_name}</Typography.Text></Space>) },
    { title: '字段数', dataIndex: 'field_count', width: 90 },
    { title: '结构状态', dataIndex: 'structure_check_status', width: 120,
      render: (v) => { const m = STATUS[v] || { label: v, color: 'default' }; return <Tag color={m.color}>{m.label}</Tag>; } },
    { title: '操作', key: 'op', width: 120,
      render: (_, r) => <Button size="small" type="link" icon={<DiffOutlined />} onClick={() => setTarget(r)}>查看差异</Button> },
  ];

  return (
    <Card
      title={<Space><Typography.Text strong>结构巡检</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>对比纳管表的「已保存字段配置」与远程库实时结构,定位列级 新增 / 删除 / 类型变更</Typography.Text></Space>}
      extra={<Space>
        <Input allowClear placeholder="表名" style={{ width: 160 }} value={kw} onChange={(e) => setKw(e.target.value)} />
        <Select allowClear placeholder="结构状态" style={{ width: 140 }} value={statusFilter} onChange={setStatusFilter}
          options={[{ value: 'changed', label: '已变更' }, { value: 'error', label: '巡检异常' }, { value: 'normal', label: '正常' }]} />
        <Button icon={<ReloadOutlined />} onClick={load} />
      </Space>}
    >
      <Table rowKey="id" loading={!tables} dataSource={filtered} columns={columns} size="middle"
        pagination={{ pageSize: 12 }} locale={{ emptyText: <Empty description="暂无纳管表" /> }} />
      <DiffDrawer table={target} onClose={() => setTarget(null)} />
    </Card>
  );
}

function DiffDrawer({ table, onClose }: { table: ManagedTable | null; onClose: () => void }) {
  const { message } = App.useApp();
  const [diff, setDiff] = useState<StructureDiff | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!table) { setDiff(null); return; }
    setLoading(true); setDiff(null);
    fetchStructureDiff(table.id)
      .then(setDiff)
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  }, [table]);

  const colCols = (extra: ColumnsType<any>): ColumnsType<any> => [
    { title: '字段', dataIndex: 'field_name', render: (v, r) => (
      <Space size={4}><code>{v}</code>{r.field_alias && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.field_alias}</Typography.Text>}</Space>) },
    ...extra,
  ];
  const total = diff ? diff.summary.added + diff.summary.removed + diff.summary.type_changed : 0;

  return (
    <Drawer open={!!table} onClose={onClose} width={620} title={`结构差异 · ${table?.table_alias || table?.table_name || ''}`}>
      {loading && <Typography.Text type="secondary">巡检中…</Typography.Text>}
      {diff && (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Row gutter={12}>
            <Col span={8}><Statistic title="新增列" value={diff.summary.added} styles={{ content: { color: '#52c41a' } }} /></Col>
            <Col span={8}><Statistic title="删除列" value={diff.summary.removed} styles={{ content: { color: '#ff4d4f' } }} /></Col>
            <Col span={8}><Statistic title="类型变更" value={diff.summary.type_changed} styles={{ content: { color: '#faad14' } }} /></Col>
          </Row>
          {total === 0 && <Empty description="远程结构与已保存配置一致" />}
          {!!diff.added.length && (
            <div><Typography.Text strong style={{ color: '#52c41a' }}>新增列(远程有、配置无)</Typography.Text>
              <Table size="small" rowKey="field_name" pagination={false} dataSource={diff.added}
                columns={colCols([{ title: '类型', dataIndex: 'db_data_type' }, { title: '备注', dataIndex: 'column_comment', render: (v) => v || '—' }])} /></div>)}
          {!!diff.removed.length && (
            <div><Typography.Text strong style={{ color: '#ff4d4f' }}>删除列(配置有、远程无)</Typography.Text>
              <Table size="small" rowKey="field_name" pagination={false} dataSource={diff.removed}
                columns={colCols([{ title: '原类型', dataIndex: 'db_data_type' }])} /></div>)}
          {!!diff.type_changed.length && (
            <div><Typography.Text strong style={{ color: '#faad14' }}>类型变更</Typography.Text>
              <Table size="small" rowKey="field_name" pagination={false} dataSource={diff.type_changed}
                columns={colCols([{ title: '配置类型', dataIndex: 'saved_type' },
                  { title: '远程类型', dataIndex: 'live_type', render: (v) => <Tag color="gold">{v}</Tag> }])} /></div>)}
        </Space>
      )}
    </Drawer>
  );
}
