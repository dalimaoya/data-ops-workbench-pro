import { useEffect, useState } from 'react';
import { Drawer, Descriptions, Table, Tag, Typography, Skeleton, Space, Button, App, Input } from 'antd';
import { CheckOutlined, RollbackOutlined, SyncOutlined, UndoOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import {
  fetchSubmissionDetail, reviewSubmission, writebackSubmission, undoWritebackSubmission,
} from '../../api';
import type { SubmissionDetail, SubmissionField } from '../../api/types';

// 后端错误体是 { detail: "..." };取 detail 作为提示文案。
const errText = (e: any): string =>
  e?.response?.data?.detail || e?.message || '操作失败';

type Status = SubmissionDetail['status'];
const STATUS: Record<Status, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  submitted: { label: '已提交', color: 'blue' },
  returned: { label: '已退回', color: 'orange' },
  approved: { label: '已审核', color: 'cyan' },
  written_back: { label: '已回写', color: 'green' },
};
const OP: Record<string, { label: string; color: string }> = {
  insert: { label: '新增追加', color: 'green' },
  update: { label: '覆盖更新', color: 'gold' },
  '-': { label: '按主键自动判定', color: 'default' },
};

interface Props {
  open: boolean;
  submissionId: number | null;
  onClose: () => void;
  onStatusChange?: (id: number, status: Status) => void;
}

export default function SubmissionDetailDrawer({ open, submissionId, onClose, onStatusChange }: Props) {
  const { message, modal } = App.useApp();
  const [data, setData] = useState<SubmissionDetail | null>(null);
  const [status, setStatus] = useState<Status>('submitted');
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open && submissionId != null) {
      setData(null); setComment('');
      fetchSubmissionDetail(submissionId).then((d) => { setData(d); setStatus(d.status); });
    }
  }, [open, submissionId]);

  const applyStatus = (s: Status, msg: string) => {
    setStatus(s);
    if (data) onStatusChange?.(data.id, s);
    message.success(msg);
  };

  // 串行动作:置 busy,调真后端,成功落地状态,失败弹后端 detail。
  const run = async (fn: () => Promise<{ status: Status }>, okMsg: string) => {
    if (!data) return;
    setBusy(true);
    try {
      const r = await fn();
      applyStatus(r.status, okMsg);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const approve = () => run(() => reviewSubmission(data!.id, 'approve'), '已审核通过');
  const reject = () => {
    if (!comment.trim()) { message.warning('退回请填写意见'); return; }
    run(() => reviewSubmission(data!.id, 'return', comment.trim()), '已退回填报人');
  };
  const writeback = () => {
    if (!data) return;
    modal.confirm({
      title: '回写到业务表',
      icon: null,
      content: (
        <Space orientation="vertical" size={8} style={{ marginTop: 8 }}>
          <Space>写入方式:<Tag color={OP[data.operation_type]?.color}>{OP[data.operation_type]?.label}</Tag></Space>
          <Typography.Text type="secondary">回写前自动备份目标表;依次执行 预演 → 备份 → 写入,完成后状态变为「已回写」。如需回退可点「撤销回写」或从备份版本恢复。</Typography.Text>
        </Space>
      ),
      okText: '确认回写', cancelText: '取消',
      onOk: () => run(() => writebackSubmission(data.id), '已回写业务表(预演→备份→执行)'),
    });
  };
  const undo = () => {
    if (!data) return;
    modal.confirm({
      title: '撤销本次回写',
      icon: null,
      content: (
        <Typography.Text type="secondary">
          按本次回写的变更记录还原业务表(覆盖更新→还原旧值,新增追加→删除该行);回写后又被改动的行会自动跳过。撤销后状态回到「已审核」。
        </Typography.Text>
      ),
      okText: '确认撤销', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: () => run(() => undoWritebackSubmission(data.id), '已撤销回写(还原业务表)'),
    });
  };

  const extra = status === 'submitted'
    ? <Space><Button danger icon={<RollbackOutlined />} loading={busy} onClick={reject}>退回</Button><Button type="primary" icon={<CheckOutlined />} loading={busy} onClick={approve}>审核通过</Button></Space>
    : status === 'approved'
      ? <Button type="primary" icon={<SyncOutlined />} loading={busy} onClick={writeback}>回写业务表</Button>
      : status === 'written_back'
        ? <Button danger icon={<UndoOutlined />} loading={busy} onClick={undo}>撤销回写</Button>
        : null;

  const columns: ColumnsType<SubmissionField> = [
    { title: '字段', dataIndex: 'label', width: 160, render: (v, r) => <Space size={4}><span>{v}</span>{r.is_pk && <Tag color="gold">主键</Tag>}</Space> },
    { title: '字段名', dataIndex: 'field_key', width: 160, render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '填报值', dataIndex: 'value', render: (v) => v ? <span>{v}</span> : <Typography.Text type="secondary">(空)</Typography.Text> },
  ];

  return (
    <Drawer title="填报内容" open={open} onClose={onClose} size="large" extra={extra}>
      {!data ? <Skeleton active /> : (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Descriptions size="small" column={2} bordered styles={{ label: { width: 90 } }}>
            <Descriptions.Item label="表单">{data.form_name}</Descriptions.Item>
            <Descriptions.Item label="编号"><Typography.Text code style={{ fontSize: 12 }}>{data.submission_code}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="填报人">{data.submitter_user}</Descriptions.Item>
            <Descriptions.Item label="周期"><Tag>{data.period_label}</Tag></Descriptions.Item>
            <Descriptions.Item label="状态"><Tag color={STATUS[status]?.color}>{STATUS[status]?.label}</Tag></Descriptions.Item>
            <Descriptions.Item label="写入方式"><Tag color={OP[data.operation_type]?.color}>{OP[data.operation_type]?.label}</Tag></Descriptions.Item>
          </Descriptions>

          <Table rowKey="field_key" dataSource={data.fields} columns={columns} pagination={false} size="small" />

          {status === 'submitted' && (
            <Input.TextArea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="审核意见(退回时必填)" />
          )}
          {status === 'returned' && <Typography.Text type="warning">已退回,等待填报人修改后重新提交。</Typography.Text>}
          {status === 'written_back' && <Typography.Text type="success">已写入业务表(批次可在日志/版本中追溯)。</Typography.Text>}
        </Space>
      )}
    </Drawer>
  );
}
