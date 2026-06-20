import { useEffect, useState } from 'react';
import { Card, Table, Tag, Space, Typography, Segmented, Button, Select, Empty } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useProject } from '../../context/ProjectContext';
import { fetchSubmissions, fetchForms, fetchFormBatches } from '../../api';
import type { SubmissionItem, FormItem, BatchItem, BatchStatus } from '../../api/types';
import SubmissionDetailDrawer from './SubmissionDetailDrawer';
import BatchDetailDrawer from './BatchDetailDrawer';

const STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  submitted: { label: '已提交', color: 'blue' },
  returned: { label: '已退回', color: 'orange' },
  approved: { label: '已审核', color: 'cyan' },
  written_back: { label: '已回写', color: 'green' },
};
const BATCH_STATUS: Record<BatchStatus, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  submitted: { label: '待审核', color: 'blue' },
  approved: { label: '已审核', color: 'cyan' },
  returned: { label: '已退回', color: 'orange' },
  partially_returned: { label: '部分退回', color: 'gold' },
  written_back: { label: '已回写', color: 'green' },
  partially_written_back: { label: '部分回写', color: 'lime' },
  failed: { label: '回写失败', color: 'red' },
};
const OP: Record<string, { label: string; color: string }> = {
  insert: { label: '新增追加', color: 'green' },
  update: { label: '覆盖更新', color: 'gold' },
  '-': { label: '—', color: 'default' },
};

export default function RecordList() {
  const { currentProjectId } = useProject();
  const [mode, setMode] = useState<'单据' | '台账'>('单据');

  // 单据(单条提交)
  const [rows, setRows] = useState<SubmissionItem[] | null>(null);
  const [scope, setScope] = useState('全部');
  const [detailId, setDetailId] = useState<number | null>(null);

  // 台账(批量批次)
  const [forms, setForms] = useState<FormItem[]>([]);
  const [formId, setFormId] = useState<number | undefined>();
  const [batches, setBatches] = useState<BatchItem[] | null>(null);
  const [batchId, setBatchId] = useState<number | null>(null);

  useEffect(() => {
    if (!currentProjectId) return;
    setRows(null); fetchSubmissions(currentProjectId).then(setRows);
    fetchForms(currentProjectId).then((fs) => {
      const ledger = fs.filter((f) => f.multi_row_enabled);
      setForms(ledger);
      setFormId((cur) => cur ?? ledger[0]?.id);
    });
  }, [currentProjectId]);

  const loadBatches = (fid?: number) => {
    const id = fid ?? formId;
    if (id == null) { setBatches([]); return; }
    setBatches(null);
    fetchFormBatches(id).then(setBatches);
  };
  useEffect(() => { if (mode === '台账' && formId != null) loadBatches(formId); }, [mode, formId]);

  const columns: ColumnsType<SubmissionItem> = [
    { title: '提交编号', dataIndex: 'submission_code', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '表单', dataIndex: 'form_name' },
    { title: '填报人', dataIndex: 'submitter_user' },
    { title: '周期', dataIndex: 'period_label', render: (v) => <Tag>{v}</Tag> },
    { title: '写入方式', dataIndex: 'operation_type', width: 110, render: (v) => <Tag color={OP[v]?.color}>{OP[v]?.label}</Tag> },
    { title: '状态', dataIndex: 'status', width: 100, render: (v) => <Tag color={STATUS[v]?.color}>{STATUS[v]?.label}</Tag> },
    { title: '提交时间', dataIndex: 'submitted_at', render: (v) => <Typography.Text type="secondary">{v}</Typography.Text> },
    { title: '操作', key: 'op', width: 80, render: (_, r) => <Button size="small" type="link" onClick={() => setDetailId(r.id)}>查看</Button> },
  ];

  const filtered = (rows ?? []).filter((r) => {
    if (scope === '待审核') return r.status === 'submitted';
    if (scope === '已回写') return r.status === 'written_back';
    return true;
  });

  const batchColumns: ColumnsType<BatchItem> = [
    { title: '批次号', dataIndex: 'batch_code', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '填报人', dataIndex: 'submitter_user' },
    { title: '行数', dataIndex: 'row_total', width: 80, render: (v) => <Tag>{v} 行</Tag> },
    { title: '进度', key: 'prog', width: 200, render: (_, r) => <Typography.Text type="secondary" style={{ fontSize: 12 }}>待审 {r.row_submitted} · 已审 {r.row_approved} · 已回写 {r.row_written_back}{r.row_failed ? ` · 失败 ${r.row_failed}` : ''}</Typography.Text> },
    { title: '状态', dataIndex: 'status', width: 100, render: (v: BatchStatus) => <Tag color={BATCH_STATUS[v]?.color}>{BATCH_STATUS[v]?.label ?? v}</Tag> },
    { title: '提交时间', dataIndex: 'submitted_at', width: 160, render: (v) => <Typography.Text type="secondary">{(v || '').replace('T', ' ').slice(0, 16) || '—'}</Typography.Text> },
    { title: '操作', key: 'op', width: 80, render: (_, r) => <Button size="small" type="link" onClick={() => setBatchId(r.id)}>审核/回写</Button> },
  ];

  return (
    <Card
      title={
        <Space>
          <Typography.Text strong>填报记录</Typography.Text>
          <Segmented size="small" options={['单据', '台账']} value={mode} onChange={(v) => setMode(v as '单据' | '台账')} />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{mode === '单据' ? '单条单据 · 审核后回写' : '批量台账 · 整批审核 / 回写'}</Typography.Text>
        </Space>
      }
      extra={mode === '单据'
        ? <Segmented options={['全部', '待审核', '已回写']} value={scope} onChange={(v) => setScope(v as string)} />
        : (
          <Space>
            <Select
              size="small" style={{ width: 240 }} placeholder="选择台账表单" value={formId} onChange={setFormId}
              options={forms.map((f) => ({ value: f.id, label: f.form_name }))}
              notFoundContent="本项目暂无台账(多行)表单"
            />
            <Button size="small" icon={<ReloadOutlined />} onClick={() => loadBatches()}>刷新</Button>
          </Space>
        )}
    >
      {mode === '单据' ? (
        <>
          <Table rowKey="id" loading={!rows} dataSource={filtered} columns={columns} pagination={{ pageSize: 10 }} scroll={{ x: 'max-content' }} />
          <SubmissionDetailDrawer
            open={detailId != null}
            submissionId={detailId}
            onClose={() => setDetailId(null)}
            onStatusChange={(id, s) => setRows((prev) => (prev ?? []).map((r) => (r.id === id ? { ...r, status: s } : r)))}
          />
        </>
      ) : forms.length === 0 ? (
        <Empty description="本项目暂无台账(多行)表单;新建表单时选「多条台账」即可。" />
      ) : (
        <>
          <Table rowKey="id" loading={batches === null} dataSource={batches ?? []} columns={batchColumns} pagination={{ pageSize: 10 }} scroll={{ x: 'max-content' }} locale={{ emptyText: '该表单暂无台账批次' }} />
          <BatchDetailDrawer open={batchId != null} batchId={batchId} onClose={() => setBatchId(null)} onChanged={() => loadBatches()} />
        </>
      )}
    </Card>
  );
}
