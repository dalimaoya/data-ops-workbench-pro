import { useEffect, useState } from 'react';
import {
  Card, Table, Tag, Space, Button, Input, Select, DatePicker, Typography, App, Modal, Alert, Statistic, Row, Col, Tooltip,
} from 'antd';
import { ReloadOutlined, SearchOutlined, RollbackOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useProject } from '../../context/ProjectContext';
import { useAuth } from '../../context/AuthContext';
import { fetchAllBackupVersions, previewRollback, executeRollback } from '../../api';
import type { BackupVersion, RollbackPreview } from '../../api/types';

const PAGE_SIZE = 20;
const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';
const fmt = (t?: string | null) => (t ? dayjs(t).format('YYYY-MM-DD HH:mm:ss') : '—');

// 备份来源:每次对纳管库表的写入(运维编辑/导入/填报回写/场景恢复)都会留一版。
const TRIGGER: Record<string, { label: string; color: string }> = {
  triggered_by_form_fill_writeback_prepare: { label: '填报回写', color: 'green' },
  triggered_by_form_batch_writeback: { label: '填报批量回写', color: 'green' },
  triggered_by_writeback: { label: '数据回写', color: 'blue' },
  triggered_by_inline_insert: { label: '在线新增', color: 'gold' },
  triggered_by_inline_update: { label: '在线修改', color: 'gold' },
  triggered_by_batch_insert: { label: '批量导入', color: 'orange' },
  triggered_by_delete: { label: '删除行', color: 'volcano' },
  triggered_by_clear: { label: '清空表', color: 'red' },
  triggered_by_rollback: { label: '版本回退', color: 'purple' },
  triggered_by_scene_restore: { label: '场景恢复', color: 'cyan' },
};
const triggerMeta = (t?: string) => TRIGGER[t || ''] || { label: (t || '').replace('triggered_by_', '') || '—', color: 'default' };
const TRIGGER_OPTIONS = Object.entries(TRIGGER).map(([value, m]) => ({ value, label: m.label }));

export default function VersionRollback() {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const { user } = useAuth();
  const canRollback = user?.role === 'admin' || user?.role === 'superadmin';

  const [draft, setDraft] = useState<{ table?: string; trigger?: string; operator?: string; range?: any }>({});
  const [q, setQ] = useState<any>({ project_id: currentProjectId });
  const [rows, setRows] = useState<BackupVersion[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<BackupVersion | null>(null);  // 预览/回退目标

  useEffect(() => { setQ((p: any) => ({ ...p, project_id: currentProjectId })); }, [currentProjectId]);

  const run = (p: number) => {
    setLoading(true);
    fetchAllBackupVersions({ ...q, page: p, page_size: PAGE_SIZE })
      .then((r) => { setRows(r.items); setTotal(r.total); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(() => { setPage(1); run(1); /* eslint-disable-next-line */ }, [JSON.stringify(q)]);

  const apply = () => setQ({
    project_id: currentProjectId,
    table_name: draft.table?.trim() || undefined,
    trigger_type: draft.trigger || undefined,
    operator_user: draft.operator?.trim() || undefined,
    start_time: draft.range?.[0]?.format('YYYY-MM-DDTHH:mm:ss'),
    end_time: draft.range?.[1]?.format('YYYY-MM-DDTHH:mm:ss'),
  });
  const reset = () => { setDraft({}); setQ({ project_id: currentProjectId }); };

  const columns: ColumnsType<BackupVersion> = [
    { title: '备份时间', dataIndex: 'backup_time', width: 170, render: fmt },
    { title: '表', dataIndex: 'table_alias', ellipsis: true,
      render: (v, r) => <Space orientation="vertical" size={0}><span>{v || r.table_name}</span>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.table_name}{r.datasource_name ? ` · ${r.datasource_name}` : ''}</Typography.Text></Space> },
    { title: '来源', dataIndex: 'trigger_type', width: 120, render: (v) => { const m = triggerMeta(v); return <Tag color={m.color}>{m.label}</Tag>; } },
    { title: '行数', dataIndex: 'record_count', width: 90, render: (v) => v ?? '—' },
    { title: '版本号', dataIndex: 'backup_version_no', width: 200, ellipsis: true,
      render: (v, r) => <Tooltip title={r.related_writeback_batch_no ? `关联回写批次:${r.related_writeback_batch_no}` : v}><span>{v}</span></Tooltip> },
    { title: '操作人', dataIndex: 'operator_user', width: 110, render: (v) => v || '—' },
    { title: '状态', dataIndex: 'storage_status', width: 90,
      render: (v, r) => v !== 'valid' ? <Tag>{v}</Tag> : (r.can_rollback ? <Tag color="green">可回退</Tag> : <Tag color="default">不可回退</Tag>) },
    {
      title: '操作', key: 'op', width: 110, fixed: 'right',
      render: (_, r) => (
        <Button size="small" type="link" icon={<RollbackOutlined />}
          disabled={!r.can_rollback || r.storage_status !== 'valid'}
          onClick={() => setTarget(r)}>预览/回退</Button>
      ),
    },
  ];

  return (
    <Card
      title={<Space><Typography.Text strong>版本回退</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>对纳管库表的每次写入(运维编辑 / 数据导入 / 填报回写 / 场景恢复)都会留一版,可整表回退到任一历史版本</Typography.Text></Space>}
    >
      <Space wrap style={{ marginBottom: 12 }}>
        <Input allowClear placeholder="表名" style={{ width: 150 }} value={draft.table}
          onChange={(e) => setDraft((d) => ({ ...d, table: e.target.value }))} onPressEnter={apply} />
        <Select allowClear placeholder="来源" style={{ width: 150 }} value={draft.trigger}
          onChange={(v) => setDraft((d) => ({ ...d, trigger: v }))} options={TRIGGER_OPTIONS} />
        <Input allowClear placeholder="操作人" style={{ width: 130 }} value={draft.operator}
          onChange={(e) => setDraft((d) => ({ ...d, operator: e.target.value }))} onPressEnter={apply} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={() => run(page)} />
      </Space>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: (p) => { setPage(p); run(p); }, showTotal: (t) => `共 ${t} 条` }} />

      <RollbackModal version={target} canRollback={canRollback}
        onClose={() => setTarget(null)} onDone={() => { setTarget(null); run(page); }} />
    </Card>
  );
}

function RollbackModal({ version, canRollback, onClose, onDone }: {
  version: BackupVersion | null; canRollback: boolean; onClose: () => void; onDone: () => void;
}) {
  const { message } = App.useApp();
  const [preview, setPreview] = useState<RollbackPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [rolling, setRolling] = useState(false);

  useEffect(() => {
    if (!version) { setPreview(null); return; }
    setLoading(true);
    previewRollback(version.id)
      .then(setPreview)
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  }, [version]);

  const doRollback = () => {
    if (!version) return;
    setRolling(true);
    executeRollback(version.id)
      .then(() => { message.success('已回退到该版本'); onDone(); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setRolling(false));
  };

  const blocked = !!preview?.blocking_warnings?.length;
  const m = triggerMeta(version?.trigger_type);

  return (
    <Modal open={!!version} onCancel={onClose} width={560}
      title={`回退预览 · ${version?.table_alias || version?.table_name || ''}`}
      footer={[
        <Button key="c" onClick={onClose}>取消</Button>,
        <Button key="r" type="primary" danger icon={<RollbackOutlined />} loading={rolling}
          disabled={!canRollback || blocked || loading}
          onClick={doRollback}>确认回退</Button>,
      ]}>
      <Space orientation="vertical" size={12} style={{ width: '100%' }}>
        <Space size={8} wrap>
          <Tag color={m.color}>{m.label}</Tag>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{version?.backup_version_no} · {fmt(version?.backup_time)}</Typography.Text>
        </Space>
        {preview && (
          <Row gutter={16}>
            <Col span={12}><Statistic title="当前表行数" value={preview.current_record_count} /></Col>
            <Col span={12}><Statistic title="回退后行数(备份版本)" value={preview.backup_record_count} styles={{ content: { color: '#1677ff' } }} /></Col>
          </Row>
        )}
        {preview?.warnings?.map((w, i) => <Alert key={`w${i}`} type="warning" showIcon message={w} />)}
        {preview?.blocking_warnings?.map((w, i) => <Alert key={`b${i}`} type="error" showIcon message={w} />)}
        {!blocked && (
          <Alert type="info" showIcon
            message="回退会用该备份版本整表覆盖当前数据,且本次回退前会再自动备份一版(可再回退)。请确认后操作。" />
        )}
        {!canRollback && <Alert type="warning" showIcon message="仅管理员可执行回退,你当前为只读。" />}
      </Space>
    </Modal>
  );
}
