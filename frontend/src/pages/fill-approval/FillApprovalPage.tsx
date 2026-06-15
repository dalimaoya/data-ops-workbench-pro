import { useEffect, useState, useCallback } from 'react';
import {
  Card, Table, Button, Tag, Space, Segmented, message, Typography, Modal, Input, Descriptions,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useProjectContext } from '../../context/ProjectContext';
import { listFillApprovals, decideFillApproval, type FillApproval } from '../../api/formApproval';

const { Title, Text } = Typography;

const STATUS_COLOR: Record<string, string> = {
  pending: 'processing', approved: 'success', returned: 'warning', rejected: 'error',
};
const ACTIONS = [
  { action: 'approve', label: '通过', type: 'primary' as const },
  { action: 'return', label: '退回', type: 'default' as const },
  { action: 'reject', label: '驳回', type: 'default' as const, danger: true },
];

export default function FillApprovalPage() {
  const { projectId } = useProjectContext();
  const [rows, setRows] = useState<FillApproval[]>([]);
  const [status, setStatus] = useState<string>('pending');
  const [loading, setLoading] = useState(false);
  const [current, setCurrent] = useState<FillApproval | null>(null);
  const [comment, setComment] = useState('');
  const [deciding, setDeciding] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId };
      if (status !== 'all') params.status = status;
      const res = await listFillApprovals(params);
      setRows(Array.isArray(res.data.items) ? res.data.items : []);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '加载失败');
    } finally {
      setLoading(false);
    }
  }, [projectId, status]);

  useEffect(() => { load(); }, [load]);

  const decide = async (action: string) => {
    if (!current) return;
    setDeciding(true);
    try {
      await decideFillApproval(current.id, { action, comment: comment || undefined });
      message.success('已处理');
      setCurrent(null);
      setComment('');
      load();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '处理失败');
    } finally {
      setDeciding(false);
    }
  };

  const cols: ColumnsType<FillApproval> = [
    { title: '审批号', dataIndex: 'approval_code', width: 160 },
    { title: '提交', render: (_, r) => {
      const s = (r.submission || {}) as Record<string, any>;
      return <Text style={{ fontSize: 12 }}>{s.submission_code || r.target_id}（{s.submitter_user || '-'}）</Text>;
    } },
    { title: '类型', dataIndex: 'approval_type', width: 120 },
    { title: '状态', dataIndex: 'status', width: 90, render: (s) => <Tag color={STATUS_COLOR[s]}>{s}</Tag> },
    { title: '发起人', dataIndex: 'requested_by', width: 100 },
    { title: '发起时间', dataIndex: 'request_time', width: 170, render: (t) => (t ? new Date(t).toLocaleString('zh-CN') : '-') },
    { title: '', width: 80, render: (_, r) => (r.status === 'pending'
      ? <Button size="small" type="link" onClick={() => { setCurrent(r); setComment(''); }}>审批</Button> : null) },
  ];

  const sub = (current?.submission || {}) as Record<string, any>;

  return (
    <div>
      <Title level={4}>填报审批</Title>
      <Card size="small">
        <Space style={{ marginBottom: 12 }} wrap>
          <Segmented value={status} onChange={(v) => setStatus(v as string)}
            options={[{ label: '待审批', value: 'pending' }, { label: '已通过', value: 'approved' },
              { label: '已退回', value: 'returned' }, { label: '已驳回', value: 'rejected' }, { label: '全部', value: 'all' }]} />
          <Button size="small" icon={<ReloadOutlined />} onClick={load}>刷新</Button>
        </Space>
        <Table<FillApproval> rowKey="id" size="small" loading={loading} columns={cols} dataSource={rows}
          pagination={{ pageSize: 10 }} locale={{ emptyText: '无填报审批' }} />
      </Card>

      <Modal
        title={`审批 ${current?.approval_code || ''}`} open={!!current} onCancel={() => setCurrent(null)}
        footer={ACTIONS.map(a => (
          <Button key={a.action} type={a.type} danger={a.danger} loading={deciding} onClick={() => decide(a.action)}>{a.label}</Button>
        ))}
      >
        {current && (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label="提交编号">{sub.submission_code || current.target_id}</Descriptions.Item>
              <Descriptions.Item label="填报人">{sub.submitter_user || '-'}</Descriptions.Item>
              <Descriptions.Item label="目录">{sub.folder_id ?? current.folder_id ?? '-'}</Descriptions.Item>
              <Descriptions.Item label="数据">
                <Text style={{ fontSize: 12 }}>{JSON.stringify(sub.data ?? sub.data_json ?? {})}</Text>
              </Descriptions.Item>
            </Descriptions>
            <Input.TextArea rows={2} placeholder="审批意见（可选）" value={comment} onChange={(e) => setComment(e.target.value)} />
          </Space>
        )}
      </Modal>
    </div>
  );
}
