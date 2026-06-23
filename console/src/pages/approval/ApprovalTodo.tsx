import { useEffect, useState } from 'react';
import { Card, Table, Tag, Space, Button, Typography, Empty, App, Popconfirm, Modal, Input } from 'antd';
import { CheckOutlined, RollbackOutlined, ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchMyApprovalTasks, reviewSubmission, reviewBatch } from '../../api';
import type { ApprovalTaskItem } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

export default function ApprovalTodo() {
  const { message } = App.useApp();
  const [tasks, setTasks] = useState<ApprovalTaskItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [acting, setActing] = useState<number | null>(null);
  const [returnModal, setReturnModal] = useState<ApprovalTaskItem | null>(null);
  const [returnComment, setReturnComment] = useState('');

  const load = () => {
    setLoading(true);
    fetchMyApprovalTasks().then(setTasks).catch((e) => message.error(errText(e))).finally(() => setLoading(false));
  };
  useEffect(load, []);

  const act = async (t: ApprovalTaskItem, action: 'approve' | 'return', comment?: string) => {
    setActing(t.task_id);
    try {
      if (t.biz_target_type === 'batch') await reviewBatch(t.biz_target_id, action, comment);
      else await reviewSubmission(t.biz_target_id, action, comment);
      message.success(action === 'approve' ? '已通过' : '已退回');
      setReturnModal(null); setReturnComment('');
      load();
    } catch (e) { message.error(errText(e)); }
    finally { setActing(null); }
  };

  const columns: ColumnsType<ApprovalTaskItem> = [
    {
      title: '表单 / 业务',
      render: (_, t) => (
        <Space orientation="vertical" size={0}>
          <span style={{ fontWeight: 500 }}>{t.form_name || `#${t.biz_target_id}`}</span>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t.biz_type_label} · {t.biz_target_type === 'batch' ? '台账批次' : '单据'}</Typography.Text>
        </Space>
      ),
    },
    {
      title: '当前节点', width: 200,
      render: (_, t) => <Space><Tag color="blue">{t.node_name || '审批'}</Tag><Typography.Text type="secondary" style={{ fontSize: 12 }}>第 {t.node_seq + 1}/{t.total_nodes} 级</Typography.Text></Space>,
    },
    { title: '提交人', dataIndex: 'submitter_user', width: 120, render: (v, t) => v || t.initiator_user || '-' },
    { title: '提交时间', dataIndex: 'started_at', width: 160, render: (v) => v || '-' },
    {
      title: '操作', key: 'op', width: 180,
      render: (_, t) => (
        <Space size={6}>
          <Popconfirm title="通过该审批?" onConfirm={() => act(t, 'approve')} okText="通过" cancelText="取消">
            <Button size="small" type="primary" icon={<CheckOutlined />} loading={acting === t.task_id}>通过</Button>
          </Popconfirm>
          <Button size="small" danger icon={<RollbackOutlined />} loading={acting === t.task_id}
            onClick={() => { setReturnComment(''); setReturnModal(t); }}>退回</Button>
        </Space>
      ),
    },
  ];

  return (
    <Card>
      <Space style={{ marginBottom: 12, width: '100%', justifyContent: 'space-between' }} wrap>
        <Space orientation="vertical" size={0}>
          <Typography.Text strong style={{ fontSize: 15 }}>我的待办</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>需要你审批的填报单据 / 台账批次(按审批流当前节点解析到你)。审批动作复用填报审批链。</Typography.Text>
        </Space>
        <Button icon={<ReloadOutlined />} onClick={load} />
      </Space>
      <Table rowKey="task_id" loading={loading} dataSource={tasks} columns={columns} size="middle"
        pagination={{ pageSize: 10 }} locale={{ emptyText: <Empty description="暂无待办" /> }} />

      <Modal title="退回" open={!!returnModal} onCancel={() => setReturnModal(null)}
        okText="确认退回" cancelText="取消" okButtonProps={{ danger: true, loading: acting === returnModal?.task_id }}
        onOk={() => {
          if (!returnComment.trim()) { message.warning('请填写退回意见'); return; }
          if (returnModal) act(returnModal, 'return', returnComment.trim());
        }}>
        <Typography.Paragraph type="secondary">退回「{returnModal?.form_name || returnModal?.biz_target_id}」给提交人,请填写意见:</Typography.Paragraph>
        <Input.TextArea rows={3} value={returnComment} onChange={(e) => setReturnComment(e.target.value)} placeholder="退回意见(必填)" />
      </Modal>
    </Card>
  );
}
