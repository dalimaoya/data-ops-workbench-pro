import { useEffect, useState, useCallback } from 'react';
import {
  Card, Table, Button, Tag, Space, Segmented, message, Typography, Modal, Input, Descriptions,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from 'react-i18next';
import { useProjectContext } from '../../context/ProjectContext';
import { listFillApprovals, decideFillApproval, type FillApproval } from '../../api/formApproval';

const { Title, Text } = Typography;

const STATUS_COLOR: Record<string, string> = {
  pending: 'processing', approved: 'success', returned: 'warning', rejected: 'error',
};
const ACTIONS = [
  { action: 'approve', label: 'fillApproval.actionApprove', type: 'primary' as const },
  { action: 'return', label: 'fillApproval.actionReturn', type: 'default' as const },
  { action: 'reject', label: 'fillApproval.actionReject', type: 'default' as const, danger: true },
];

export default function FillApprovalPage() {
  const { t } = useTranslation();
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
      message.error(err?.response?.data?.detail || t('fillApproval.loadFailed'));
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
      message.success(t('fillApproval.processed'));
      setCurrent(null);
      setComment('');
      load();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('fillApproval.processFailed'));
    } finally {
      setDeciding(false);
    }
  };

  const cols: ColumnsType<FillApproval> = [
    { title: t('fillApproval.colApprovalCode'), dataIndex: 'approval_code', width: 160 },
    { title: t('fillApproval.colSubmission'), render: (_, r) => {
      const s = (r.submission || {}) as Record<string, any>;
      return <Text style={{ fontSize: 12 }}>{t('fillApproval.submissionLine', { code: s.submission_code || r.target_id, user: s.submitter_user || '-' })}</Text>;
    } },
    { title: t('fillApproval.colType'), dataIndex: 'approval_type', width: 120 },
    { title: t('fillApproval.colStatus'), dataIndex: 'status', width: 90, render: (s) => <Tag color={STATUS_COLOR[s]}>{s}</Tag> },
    { title: t('fillApproval.colRequestedBy'), dataIndex: 'requested_by', width: 100 },
    { title: t('fillApproval.colRequestTime'), dataIndex: 'request_time', width: 170, render: (val) => (val ? new Date(val).toLocaleString('zh-CN') : '-') },
    { title: '', width: 80, render: (_, r) => (r.status === 'pending'
      ? <Button size="small" type="link" onClick={() => { setCurrent(r); setComment(''); }}>{t('fillApproval.review')}</Button> : null) },
  ];

  const sub = (current?.submission || {}) as Record<string, any>;

  return (
    <div>
      <Title level={4}>{t('fillApproval.pageTitle')}</Title>
      <Card size="small">
        <Space style={{ marginBottom: 12 }} wrap>
          <Segmented value={status} onChange={(v) => setStatus(v as string)}
            options={[{ label: t('fillApproval.tabPending'), value: 'pending' }, { label: t('fillApproval.tabApproved'), value: 'approved' },
              { label: t('fillApproval.tabReturned'), value: 'returned' }, { label: t('fillApproval.tabRejected'), value: 'rejected' }, { label: t('fillApproval.tabAll'), value: 'all' }]} />
          <Button size="small" icon={<ReloadOutlined />} onClick={load}>{t('fillApproval.refresh')}</Button>
        </Space>
        <Table<FillApproval> rowKey="id" size="small" loading={loading} columns={cols} dataSource={rows}
          pagination={{ pageSize: 10 }} locale={{ emptyText: t('fillApproval.empty') }} />
      </Card>

      <Modal
        title={t('fillApproval.modalTitle', { code: current?.approval_code || '' })} open={!!current} onCancel={() => setCurrent(null)}
        footer={ACTIONS.map(a => (
          <Button key={a.action} type={a.type} danger={a.danger} loading={deciding} onClick={() => decide(a.action)}>{t(a.label)}</Button>
        ))}
      >
        {current && (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label={t('fillApproval.fieldSubmissionCode')}>{sub.submission_code || current.target_id}</Descriptions.Item>
              <Descriptions.Item label={t('fillApproval.fieldSubmitter')}>{sub.submitter_user || '-'}</Descriptions.Item>
              <Descriptions.Item label={t('fillApproval.fieldFolder')}>{sub.folder_id ?? current.folder_id ?? '-'}</Descriptions.Item>
              <Descriptions.Item label={t('fillApproval.fieldData')}>
                <Text style={{ fontSize: 12 }}>{JSON.stringify(sub.data ?? sub.data_json ?? {})}</Text>
              </Descriptions.Item>
            </Descriptions>
            <Input.TextArea rows={2} placeholder={t('fillApproval.commentPlaceholder')} value={comment} onChange={(e) => setComment(e.target.value)} />
          </Space>
        )}
      </Modal>
    </div>
  );
}
