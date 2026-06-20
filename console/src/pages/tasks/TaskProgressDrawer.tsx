import { useEffect, useState } from 'react';
import { Drawer, Descriptions, Progress, Space, Button, Typography, Statistic, Row, Col, Skeleton, App } from 'antd';
import { NotificationOutlined } from '@ant-design/icons';
import { fetchTaskProgress } from '../../api';
import type { TaskProgress } from '../../api/types';
import SubmissionDetailDrawer from '../filling/SubmissionDetailDrawer';
import { DeptMatrix } from '../../components/DeptMatrix';

interface Props {
  open: boolean;
  taskIds: number[] | null;
  taskName: string;
  onClose: () => void;
}

export default function TaskProgressDrawer({ open, taskIds, taskName, onClose }: Props) {
  const { message } = App.useApp();
  const [data, setData] = useState<TaskProgress | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);

  useEffect(() => {
    if (open && taskIds && taskIds.length) {
      setData(null);
      fetchTaskProgress(taskIds).then(setData);
    }
  }, [open, taskIds]);

  return (
    <Drawer title={`任务进度 · ${taskName}`} open={open} onClose={onClose} size="large">
      {!data ? <Skeleton active /> : (
        <Space orientation="vertical" size={18} style={{ width: '100%' }}>
          <Descriptions size="small" column={2} bordered styles={{ label: { width: 90 } }}>
            <Descriptions.Item label="当前周期">{data.period_label}</Descriptions.Item>
            <Descriptions.Item label="周期区间">{data.period_start} ~ {data.period_end}</Descriptions.Item>
            <Descriptions.Item label="截止">
              <Typography.Text type={data.overdue ? 'danger' : undefined}>{data.due_at}{data.overdue && ' (已逾期)'}</Typography.Text>
            </Descriptions.Item>
            <Descriptions.Item label="冻结分母">{data.target_total} 个部门</Descriptions.Item>
          </Descriptions>

          <Row gutter={16} align="middle">
            <Col span={10}>
              <Space orientation="vertical" align="center" style={{ width: '100%' }}>
                <Progress type="dashboard" percent={Math.round(data.completion_rate * 100)} size={120} status={data.overdue ? 'exception' : undefined} />
                <Typography.Text type="secondary">{data.completed_count}/{data.target_total} 部门已完成</Typography.Text>
              </Space>
            </Col>
            <Col span={14}>
              <Row gutter={[12, 12]}>
                <Col span={12}><Statistic title="已完成" value={data.departments.filter((d) => d.status === 'written_back' || d.status === 'approved').length} styles={{ content: { color: '#0ca678' } }} /></Col>
                <Col span={12}><Statistic title="进行中" value={data.departments.filter((d) => d.status === 'submitted' || d.status === 'draft').length} styles={{ content: { color: '#1677ff' } }} /></Col>
                <Col span={12}><Statistic title="未填报" value={data.departments.filter((d) => d.status === 'pending').length} /></Col>
                <Col span={12}><Statistic title="逾期" value={data.departments.filter((d) => d.status === 'overdue').length} styles={{ content: { color: '#e8590c' } }} /></Col>
              </Row>
            </Col>
          </Row>

          <div>
            <Space style={{ justifyContent: 'space-between', width: '100%', marginBottom: 10 }}>
              <Typography.Text strong>分部门完成情况</Typography.Text>
              <Button size="small" icon={<NotificationOutlined />} onClick={() => message.success('已向所有未完成部门催办')}>一键催办未完成</Button>
            </Space>
            <DeptMatrix
              depts={data.departments}
              onView={(d) => d.submission_id != null ? setDetailId(d.submission_id) : message.info('无提交记录')}
              onRemind={(d) => message.success(`已向「${d.folder_name}」催办`)}
            />
          </div>
        </Space>
      )}
      <SubmissionDetailDrawer open={detailId != null} submissionId={detailId} onClose={() => setDetailId(null)} />
    </Drawer>
  );
}
