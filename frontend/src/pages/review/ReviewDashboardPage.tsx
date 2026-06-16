import { useEffect, useState, useCallback } from 'react';
import {
  Card, Select, Table, Button, Tag, Space, Progress, message, Typography, Row, Col, Popconfirm, Empty,
} from 'antd';
import { ReloadOutlined, SafetyCertificateOutlined, BellOutlined, CheckOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import type { ColumnsType } from 'antd/es/table';
import { useProjectContext } from '../../context/ProjectContext';
import { listFormTasks, type FormTaskItem } from '../../api/formFill';
import {
  getCompletionRate, listPeriods, listReviews, runReview, resolveReview, remindTask,
  type CompletionRate, type PeriodItem, type ReviewRecord,
} from '../../api/dataReview';

const { Title, Text } = Typography;

const REVIEW_STATUS_COLOR: Record<string, string> = {
  flagged: 'warning', passed: 'success', resolved: 'default', pending: 'processing',
};

export default function ReviewDashboardPage() {
  const { t } = useTranslation();
  const { projectId, folderId } = useProjectContext();
  const [tasks, setTasks] = useState<FormTaskItem[]>([]);
  const [taskId, setTaskId] = useState<number | undefined>();
  const [completion, setCompletion] = useState<CompletionRate | null>(null);
  const [periods, setPeriods] = useState<PeriodItem[]>([]);
  const [reviews, setReviews] = useState<ReviewRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const loadTasks = useCallback(async () => {
    try {
      const res = await listFormTasks({ project_id: projectId, folder_id: folderId });
      setTasks(Array.isArray(res.data.items) ? res.data.items : []);
    } catch { /* ignore */ }
  }, [projectId, folderId]);

  useEffect(() => { loadTasks(); }, [loadTasks]);

  const loadTaskDetail = useCallback(async (id: number) => {
    setLoading(true);
    try {
      const [c, p, r] = await Promise.all([getCompletionRate(id), listPeriods(id), listReviews(id)]);
      setCompletion(c.data);
      setPeriods(p.data.items || []);
      setReviews(r.data.items || []);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('reviewBoard.loadFailed'));
    } finally {
      setLoading(false);
    }
  }, []);

  const selectTask = (id: number) => { setTaskId(id); loadTaskDetail(id); };

  const doRun = async (review_type: string) => {
    if (!taskId) return;
    setBusy(true);
    try {
      const res = await runReview({ task_id: taskId, review_type, folder_id: folderId });
      message.success(t('reviewBoard.reviewDone', { status: res.data.review_status }));
      await loadTaskDetail(taskId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('reviewBoard.reviewFailed'));
    } finally {
      setBusy(false);
    }
  };

  const doResolve = async (id: number) => {
    try {
      await resolveReview(id);
      message.success(t('reviewBoard.resolved'));
      if (taskId) loadTaskDetail(taskId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('reviewBoard.resolveFailed'));
    }
  };

  const doRemind = async () => {
    if (!taskId) return;
    setBusy(true);
    try {
      const res = await remindTask(taskId, folderId);
      message.success(t('reviewBoard.remindDone', { notifications: res.data.notification_count ?? 0, logs: res.data.reminder_log_count ?? 0 }));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('reviewBoard.remindFailed'));
    } finally {
      setBusy(false);
    }
  };

  const ratePct = completion?.completion_rate != null ? Math.round(completion.completion_rate * 100) : null;

  const periodCols: ColumnsType<PeriodItem> = [
    { title: t('reviewBoard.colPeriod'), dataIndex: 'period_code', render: (_, r) => r.period_label || r.period_code },
    { title: t('reviewBoard.colType'), dataIndex: 'period_type', width: 90 },
    { title: t('reviewBoard.colStatus'), dataIndex: 'status', width: 90, render: (s) => <Tag>{s}</Tag> },
    { title: t('reviewBoard.colTarget'), dataIndex: 'target_total', width: 70 },
    { title: t('reviewBoard.colDue'), dataIndex: 'due_at', render: (d) => (d ? new Date(d).toLocaleString('zh-CN') : '-') },
  ];

  const reviewCols: ColumnsType<ReviewRecord> = [
    { title: t('reviewBoard.colReviewCode'), dataIndex: 'review_code', width: 150 },
    { title: t('reviewBoard.colType'), dataIndex: 'review_type', width: 110 },
    { title: t('reviewBoard.colStatus'), dataIndex: 'review_status', width: 100, render: (s) => <Tag color={REVIEW_STATUS_COLOR[s]}>{s}</Tag> },
    { title: t('reviewBoard.colSeverity'), dataIndex: 'severity', width: 80 },
    { title: t('reviewBoard.colFinding'), dataIndex: 'finding', render: (f) => <Text type="secondary" style={{ fontSize: 12 }}>{JSON.stringify(f)}</Text> },
    { title: '', width: 80, render: (_, r) => (r.review_status === 'flagged'
      ? <Popconfirm title={t('reviewBoard.markResolvedConfirm')} onConfirm={() => doResolve(r.id)}><Button size="small" type="link" icon={<CheckOutlined />}>{t('reviewBoard.resolveAction')}</Button></Popconfirm>
      : null) },
  ];

  return (
    <div>
      <Title level={4}>{t('reviewBoard.pageTitle')}</Title>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <Text>{t('reviewBoard.taskLabel')}</Text>
          <Select
            style={{ width: 320 }} placeholder={t('reviewBoard.taskPlaceholder')} value={taskId}
            options={tasks.map(item => ({ label: `${item.task_name}（${item.status}）`, value: item.id }))}
            onChange={selectTask}
          />
          {taskId && <Button size="small" icon={<ReloadOutlined />} onClick={() => loadTaskDetail(taskId)}>{t('reviewBoard.refresh')}</Button>}
          {taskId && <Button size="small" icon={<BellOutlined />} loading={busy} onClick={doRemind}>{t('reviewBoard.remindPending')}</Button>}
        </Space>
      </Card>

      {!taskId && <Empty description={t('reviewBoard.emptySelectTask')} />}

      {taskId && (
        <Row gutter={12}>
          <Col span={8}>
            <Card size="small" title={t('reviewBoard.completionRate')} loading={loading}>
              {completion ? (
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Progress type="dashboard" percent={ratePct ?? 0} format={() => (ratePct == null ? 'N/A' : `${ratePct}%`)} />
                  <Text>{t('reviewBoard.completionSummary', { target: completion.target_total, effective: completion.effective_total, completed: completion.completed_count })}</Text>
                  <Tag color={completion.snapshot ? 'green' : 'default'}>{completion.snapshot ? t('reviewBoard.snapshotMetric') : t('reviewBoard.instantMetric')}</Tag>
                  <Space wrap>
                    {Object.entries(completion.status_counts).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>)}
                  </Space>
                </Space>
              ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />}
            </Card>
          </Col>
          <Col span={16}>
            <Card size="small" title={t('reviewBoard.periodCardTitle')} loading={loading} style={{ marginBottom: 12 }}>
              <Table<PeriodItem> rowKey={(r) => String(r.period_id ?? r.period_code)} size="small"
                columns={periodCols} dataSource={periods} pagination={false} />
            </Card>
            <Card
              size="small" title={t('reviewBoard.reviewCardTitle')} loading={loading}
              extra={<Space>
                <Button size="small" icon={<SafetyCertificateOutlined />} loading={busy} onClick={() => doRun('completeness')}>{t('reviewBoard.completenessReview')}</Button>
                <Button size="small" loading={busy} onClick={() => doRun('anomaly')}>{t('reviewBoard.anomalyReview')}</Button>
              </Space>}
            >
              <Table<ReviewRecord> rowKey="id" size="small" columns={reviewCols} dataSource={reviews}
                pagination={{ pageSize: 5 }} locale={{ emptyText: t('reviewBoard.emptyReviewRecords') }} />
            </Card>
          </Col>
        </Row>
      )}
    </div>
  );
}
