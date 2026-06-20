import { useEffect, useState } from 'react';
import { Drawer, Descriptions, Table, Tag, Typography, Skeleton, Space, Button, App, Input, Alert } from 'antd';
import { CheckOutlined, RollbackOutlined, SyncOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchBatchDetail, reviewBatch, writebackBatch } from '../../api';
import type { BatchDetail, BatchRow, BatchStatus } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const STATUS: Record<BatchStatus, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  submitted: { label: '待审核', color: 'blue' },
  approved: { label: '已审核', color: 'cyan' },
  returned: { label: '已退回', color: 'orange' },
  partially_returned: { label: '部分退回', color: 'gold' },
  written_back: { label: '已回写', color: 'green' },
  partially_written_back: { label: '部分回写', color: 'lime' },
  failed: { label: '回写失败', color: 'red' },
};
const ROW_STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  submitted: { label: '待审核', color: 'blue' },
  approved: { label: '已审核', color: 'cyan' },
  returned: { label: '退回', color: 'orange' },
  written_back: { label: '已回写', color: 'green' },
  failed: { label: '失败', color: 'red' },
};
const OP: Record<string, { label: string; color: string }> = {
  insert: { label: '新增', color: 'green' },
  update: { label: '更新', color: 'gold' },
};

interface Props {
  open: boolean;
  batchId: number | null;
  onClose: () => void;
  onChanged?: () => void;
}

export default function BatchDetailDrawer({ open, batchId, onClose, onChanged }: Props) {
  const { message, modal } = App.useApp();
  const [data, setData] = useState<BatchDetail | null>(null);
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open && batchId != null) {
      setData(null); setComment('');
      fetchBatchDetail(batchId).then(setData).catch((e) => message.error(errText(e)));
    }
  }, [open, batchId, message]);

  const run = async (fn: () => Promise<unknown>, okMsg: string) => {
    if (!data) return;
    setBusy(true);
    try {
      await fn();
      message.success(okMsg);
      const fresh = await fetchBatchDetail(data.id);
      setData(fresh);
      onChanged?.();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const approve = () => run(() => reviewBatch(data!.id, 'approve'), '整批已审核通过');
  const reject = () => {
    if (!comment.trim()) { message.warning('退回请填写意见'); return; }
    run(() => reviewBatch(data!.id, 'return', comment.trim()), '整批已退回');
  };
  const writeback = () => {
    if (!data) return;
    modal.confirm({
      title: '整批回写到业务表',
      icon: null,
      content: (
        <Space orientation="vertical" size={8} style={{ marginTop: 8 }}>
          <span>本批 <b>{data.row_total}</b> 行将整批写回业务表(新增/更新按各行主键判定)。</span>
          <Typography.Text type="secondary">回写前自动整表备份;完成后状态变「已回写」。若部分失败,会标注失败行,可在该表「版本回退」整表还原。</Typography.Text>
        </Space>
      ),
      okText: '确认回写', cancelText: '取消',
      onOk: () => run(() => writebackBatch(data.id), '整批回写完成'),
    });
  };

  const st = data?.status;
  const canReview = st === 'submitted' || st === 'partially_returned';
  const extra = !data ? null : canReview
    ? <Space><Button danger icon={<RollbackOutlined />} loading={busy} onClick={reject}>退回</Button><Button type="primary" icon={<CheckOutlined />} loading={busy} onClick={approve}>审核通过</Button></Space>
    : st === 'approved'
      ? <Button type="primary" icon={<SyncOutlined />} loading={busy} onClick={writeback}>整批回写</Button>
      : null;

  // 行数据列:取所有行的 data 键并集,最多展示前 4 个键,其余收进「…」。
  const dataKeys = Array.from(new Set((data?.rows ?? []).flatMap((r) => Object.keys(r.data ?? {})))).slice(0, 4);

  const columns: ColumnsType<BatchRow> = [
    { title: '#', dataIndex: 'row_no', width: 48 },
    { title: '主键', dataIndex: 'row_pk_value', width: 90, render: (v) => v ? <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> : <Typography.Text type="secondary">新</Typography.Text> },
    { title: '写入', dataIndex: 'operation_type', width: 72, render: (v) => v ? <Tag color={OP[v]?.color}>{OP[v]?.label ?? v}</Tag> : <Typography.Text type="secondary">—</Typography.Text> },
    ...dataKeys.map((k) => ({
      title: k, dataIndex: ['data', k], key: k, ellipsis: true,
      render: (_: unknown, r: BatchRow) => { const val = r.data?.[k]; return val == null || val === '' ? <Typography.Text type="secondary">(空)</Typography.Text> : <span>{String(val)}</span>; },
    })),
    { title: '行状态', dataIndex: 'row_status', width: 84, render: (v, r) => <Space size={2} orientation="vertical"><Tag color={ROW_STATUS[v]?.color}>{ROW_STATUS[v]?.label ?? v}</Tag>{r.error_message ? <Typography.Text type="danger" style={{ fontSize: 11 }}>{r.error_message}</Typography.Text> : null}</Space> },
  ];

  return (
    <Drawer title="批量台账明细" open={open} onClose={onClose} size="large" extra={extra}>
      {!data ? <Skeleton active /> : (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Descriptions size="small" column={2} bordered styles={{ label: { width: 90 } }}>
            <Descriptions.Item label="批次号"><Typography.Text code style={{ fontSize: 12 }}>{data.batch_code}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="状态"><Tag color={STATUS[data.status]?.color}>{STATUS[data.status]?.label ?? data.status}</Tag></Descriptions.Item>
            <Descriptions.Item label="填报人">{data.submitter_user}</Descriptions.Item>
            <Descriptions.Item label="行数">共 {data.row_total} · 待审 {data.row_submitted} · 已审 {data.row_approved} · 已回写 {data.row_written_back}{data.row_failed ? ` · 失败 ${data.row_failed}` : ''}</Descriptions.Item>
            {data.writeback_batch_no && <Descriptions.Item label="回写批次" span={2}><Typography.Text code style={{ fontSize: 12 }}>{data.writeback_batch_no}</Typography.Text>{data.backup_version_no ? <Typography.Text type="secondary"> · 备份 {data.backup_version_no}</Typography.Text> : null}</Descriptions.Item>}
            {data.review_comment && <Descriptions.Item label="审批意见" span={2}>{data.review_comment}</Descriptions.Item>}
          </Descriptions>

          {st === 'failed' && <Alert type="error" showIcon title="整批回写失败" description="所有行均未写入,业务表已按备份保持原状。修正后可重试。" />}
          {st === 'partially_written_back' && <Alert type="warning" showIcon title="部分回写" description="成功行已写入,失败行见下表标注;可在目标表「版本回退」整表还原后整体重试。" />}

          <Table rowKey="id" dataSource={data.rows} columns={columns} pagination={{ pageSize: 8, hideOnSinglePage: true }} size="small" scroll={{ x: 'max-content' }} />

          {canReview && (
            <Input.TextArea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="审批意见(退回时必填)" />
          )}
        </Space>
      )}
    </Drawer>
  );
}
