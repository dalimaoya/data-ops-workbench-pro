import { useEffect, useState, useCallback } from 'react';
import {
  Card, Select, Table, Button, Tag, Space, Progress, message, Typography, Row, Col, Popconfirm, Empty,
} from 'antd';
import { ReloadOutlined, SafetyCertificateOutlined, BellOutlined, CheckOutlined } from '@ant-design/icons';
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
      message.error(err?.response?.data?.detail || '加载失败');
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
      message.success(`巡检完成：${res.data.review_status}`);
      await loadTaskDetail(taskId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '巡检失败');
    } finally {
      setBusy(false);
    }
  };

  const doResolve = async (id: number) => {
    try {
      await resolveReview(id);
      message.success('已处置');
      if (taskId) loadTaskDetail(taskId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '处置失败');
    }
  };

  const doRemind = async () => {
    if (!taskId) return;
    setBusy(true);
    try {
      const res = await remindTask(taskId, folderId);
      message.success(`已催办：通知 ${res.data.notification_count ?? 0}、记录 ${res.data.reminder_log_count ?? 0}`);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '催办失败');
    } finally {
      setBusy(false);
    }
  };

  const ratePct = completion?.completion_rate != null ? Math.round(completion.completion_rate * 100) : null;

  const periodCols: ColumnsType<PeriodItem> = [
    { title: '周期', dataIndex: 'period_code', render: (_, r) => r.period_label || r.period_code },
    { title: '类型', dataIndex: 'period_type', width: 90 },
    { title: '状态', dataIndex: 'status', width: 90, render: (s) => <Tag>{s}</Tag> },
    { title: '应填', dataIndex: 'target_total', width: 70 },
    { title: '截止', dataIndex: 'due_at', render: (d) => (d ? new Date(d).toLocaleString('zh-CN') : '-') },
  ];

  const reviewCols: ColumnsType<ReviewRecord> = [
    { title: '巡检号', dataIndex: 'review_code', width: 150 },
    { title: '类型', dataIndex: 'review_type', width: 110 },
    { title: '状态', dataIndex: 'review_status', width: 100, render: (s) => <Tag color={REVIEW_STATUS_COLOR[s]}>{s}</Tag> },
    { title: '严重度', dataIndex: 'severity', width: 80 },
    { title: '发现', dataIndex: 'finding', render: (f) => <Text type="secondary" style={{ fontSize: 12 }}>{JSON.stringify(f)}</Text> },
    { title: '', width: 80, render: (_, r) => (r.review_status === 'flagged'
      ? <Popconfirm title="标记为已处置?" onConfirm={() => doResolve(r.id)}><Button size="small" type="link" icon={<CheckOutlined />}>处置</Button></Popconfirm>
      : null) },
  ];

  return (
    <div>
      <Title level={4}>完成率与数据审查</Title>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <Text>任务：</Text>
          <Select
            style={{ width: 320 }} placeholder="选择填报任务" value={taskId}
            options={tasks.map(t => ({ label: `${t.task_name}（${t.status}）`, value: t.id }))}
            onChange={selectTask}
          />
          {taskId && <Button size="small" icon={<ReloadOutlined />} onClick={() => loadTaskDetail(taskId)}>刷新</Button>}
          {taskId && <Button size="small" icon={<BellOutlined />} loading={busy} onClick={doRemind}>催办未完成</Button>}
        </Space>
      </Card>

      {!taskId && <Empty description="选择一个任务查看完成率与审查" />}

      {taskId && (
        <Row gutter={12}>
          <Col span={8}>
            <Card size="small" title="完成率" loading={loading}>
              {completion ? (
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Progress type="dashboard" percent={ratePct ?? 0} format={() => (ratePct == null ? 'N/A' : `${ratePct}%`)} />
                  <Text>应填 {completion.target_total} · 有效 {completion.effective_total} · 完成 {completion.completed_count}</Text>
                  <Tag color={completion.snapshot ? 'green' : 'default'}>{completion.snapshot ? '快照口径' : '即时口径(legacy)'}</Tag>
                  <Space wrap>
                    {Object.entries(completion.status_counts).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>)}
                  </Space>
                </Space>
              ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />}
            </Card>
          </Col>
          <Col span={16}>
            <Card size="small" title="周期" loading={loading} style={{ marginBottom: 12 }}>
              <Table<PeriodItem> rowKey={(r) => String(r.period_id ?? r.period_code)} size="small"
                columns={periodCols} dataSource={periods} pagination={false} />
            </Card>
            <Card
              size="small" title="数据审查巡检" loading={loading}
              extra={<Space>
                <Button size="small" icon={<SafetyCertificateOutlined />} loading={busy} onClick={() => doRun('completeness')}>完整性巡检</Button>
                <Button size="small" loading={busy} onClick={() => doRun('anomaly')}>异常巡检</Button>
              </Space>}
            >
              <Table<ReviewRecord> rowKey="id" size="small" columns={reviewCols} dataSource={reviews}
                pagination={{ pageSize: 5 }} locale={{ emptyText: '暂无巡检记录，点击右上发起巡检' }} />
            </Card>
          </Col>
        </Row>
      )}
    </div>
  );
}
