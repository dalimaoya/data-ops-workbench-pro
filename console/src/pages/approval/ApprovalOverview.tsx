import { useEffect, useState } from 'react';
import { Card, Table, Tag, Space, Typography, Empty, App, Row, Col, Statistic, Segmented, Button } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchApprovalOverview, fetchApprovalInstances } from '../../api';
import type { ApprovalOverview as OverviewT, ApprovalInstanceItem } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

const STATUS: Record<string, { label: string; color: string }> = {
  running: { label: '审批中', color: 'processing' },
  approved: { label: '已通过', color: 'success' },
  returned: { label: '已退回', color: 'warning' },
  rejected: { label: '已驳回', color: 'error' },
};

const CARDS: ReadonlyArray<readonly [keyof OverviewT, string, string]> = [
  ['total', '全部', '#1677ff'],
  ['running', '审批中', '#faad14'],
  ['approved', '已通过', '#52c41a'],
  ['returned', '已退回', '#fa8c16'],
  ['rejected', '已驳回', '#ff4d4f'],
];

export default function ApprovalOverview() {
  const { message } = App.useApp();
  const [ov, setOv] = useState<OverviewT>({ running: 0, approved: 0, returned: 0, rejected: 0, total: 0 });
  const [rows, setRows] = useState<ApprovalInstanceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<string>('all');

  const load = () => {
    setLoading(true);
    Promise.all([fetchApprovalOverview(), fetchApprovalInstances(status === 'all' ? undefined : status)])
      .then(([o, r]) => { setOv(o); setRows(r); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, [status]);

  const columns: ColumnsType<ApprovalInstanceItem> = [
    {
      title: '表单 / 业务',
      render: (_, r) => (
        <Space orientation="vertical" size={0}>
          <span style={{ fontWeight: 500 }}>{r.form_name || `#${r.biz_target_id}`}</span>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.biz_type_label} · {r.biz_target_type === 'batch' ? '台账批次' : '单据'}</Typography.Text>
        </Space>
      ),
    },
    { title: '审批流', dataIndex: 'flow_name', render: (v) => v || '-' },
    { title: '进度', width: 110, render: (_, r) => <Typography.Text>{Math.min(r.current_seq + (r.status === 'approved' ? 1 : 0), r.total_nodes)}/{r.total_nodes} 级</Typography.Text> },
    { title: '状态', dataIndex: 'status', width: 100, render: (v) => <Tag color={STATUS[v]?.color}>{STATUS[v]?.label || v}</Tag> },
    { title: '提交人', dataIndex: 'submitter_user', width: 120, render: (v, r) => v || r.initiator_user || '-' },
    { title: '发起时间', dataIndex: 'started_at', width: 160, render: (v) => v || '-' },
    { title: '完成时间', dataIndex: 'finished_at', width: 160, render: (v) => v || '-' },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Row gutter={16}>
        {CARDS.map(([k, label, color]) => (
          <Col key={k} flex="1">
            <Card size="small"><Statistic title={label} value={ov[k]} styles={{ content: { color } }} /></Card>
          </Col>
        ))}
      </Row>
      <Card>
        <Space style={{ marginBottom: 12, width: '100%', justifyContent: 'space-between' }} wrap>
          <Segmented value={status} onChange={(v) => setStatus(v as string)} options={[
            { label: '全部', value: 'all' }, { label: '审批中', value: 'running' },
            { label: '已通过', value: 'approved' }, { label: '已退回', value: 'returned' }, { label: '已驳回', value: 'rejected' },
          ]} />
          <Button icon={<ReloadOutlined />} onClick={load} />
        </Space>
        <Table rowKey="id" loading={loading} dataSource={rows} columns={columns} size="middle"
          pagination={{ pageSize: 10 }} locale={{ emptyText: <Empty description="暂无审批实例" /> }} />
      </Card>
    </Space>
  );
}
