import { useEffect, useMemo, useState } from 'react';
import { Card, Table, Tag, Space, Button, Typography, Progress, Select, Popconfirm } from 'antd';
import { PlusOutlined, NotificationOutlined, BarChartOutlined, ReloadOutlined, FormOutlined, StopOutlined, PlayCircleOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons';
import { App } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { useFillTabs } from '../../context/FillTabsContext';
import { fetchTasks, fetchFolders, fetchForms, updateTaskStatus, remindTask, deleteTask } from '../../api';
import type { TaskItem, FolderNode, FormItem } from '../../api/types';
import TaskCreateModal from './TaskCreateModal';
import TaskProgressDrawer from './TaskProgressDrawer';

const CYCLE: Record<string, string> = { once: '一次性', daily: '每日', weekly: '每周', monthly: '每月' };
const STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  running: { label: '进行中', color: 'processing' },
  closed: { label: '已关闭', color: 'default' },
};

export default function TaskList() {
  const { currentProjectId } = useProject();
  const { message } = App.useApp();
  const { openForm } = useFillTabs();
  const navigate = useNavigate();
  const [rows, setRows] = useState<TaskItem[] | null>(null);
  const [depts, setDepts] = useState<FolderNode[]>([]);
  const [forms, setForms] = useState<FormItem[]>([]);

  const goFill = (task: TaskItem) => {
    const ids = task.form_ids ?? [];
    const targets = ids.map((id) => forms.find((f) => f.id === id)).filter(Boolean) as FormItem[];
    if (!targets.length) { message.warning('该任务未关联可填报的表单'); return; }
    targets.forEach((f) => openForm(f));
    navigate('/filling/workbench');
    message.success(`已打开 ${targets.length} 张表填报`);
  };
  const [deptFilter, setDeptFilter] = useState<string | undefined>();
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<TaskItem | null>(null);
  const [progress, setProgress] = useState<{ ids: number[]; name: string } | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

  const removeTask = async (task: TaskItem) => {
    setBusyId(task.id);
    try {
      await deleteTask(task.task_ids ?? [task.id]);
      message.success('任务已删除');
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusyId(null);
    }
  };

  const toggleStatus = async (task: TaskItem) => {
    const next = task.status === 'running' ? 'closed' : 'running';
    setBusyId(task.id);
    try {
      await updateTaskStatus(task.task_ids ?? [task.id], next);
      message.success(next === 'closed' ? '任务已关闭' : '任务已重开');
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusyId(null);
    }
  };

  const remind = async (task: TaskItem) => {
    setBusyId(task.id);
    try {
      const { folders, reminders } = await remindTask(task.task_ids ?? [task.id]);
      message.success(folders > 0 ? `已催办 ${folders} 个未完成部门(发出 ${reminders} 条提醒)` : '当前无未完成部门,无需催办');
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusyId(null);
    }
  };

  const load = () => {
    if (!currentProjectId) return;
    setRows(null);
    fetchTasks(currentProjectId).then(setRows);
    // 真实后端 folder_type 是 data/business/fill(无 'dept');任意目录都可作为下发对象。
    fetchFolders(currentProjectId).then(setDepts);
    fetchForms(currentProjectId).then(setForms);
  };
  useEffect(load, [currentProjectId]);

  const filtered = useMemo(() => {
    let r = rows ?? [];
    if (deptFilter) r = r.filter((t) => t.target_folders.includes(deptFilter));
    return r;
  }, [rows, deptFilter]);

  const columns: ColumnsType<TaskItem> = [
    {
      title: '任务', dataIndex: 'task_name',
      render: (v, r) => {
        const forms = r.form_names ?? (r.form_name ? [r.form_name] : []);
        const label = forms.length > 1 ? `${forms[0]} 等 ${forms.length} 张表` : forms[0] ?? '';
        return (
          <Space orientation="vertical" size={0}>
            <span style={{ fontWeight: 500 }}>{v}</span>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{label}</Typography.Text>
          </Space>
        );
      },
    },
    { title: '部门', dataIndex: 'target_folders', render: (v: string[]) => <Space size={4} wrap>{v.map((d) => <Tag key={d}>{d}</Tag>)}</Space> },
    { title: '周期', dataIndex: 'cycle_type', width: 80, render: (v) => <Tag color="blue">{CYCLE[v]}</Tag> },
    { title: '截止', dataIndex: 'due_at', width: 150, render: (v, r) => <Typography.Text type={r.overdue ? 'danger' : 'secondary'}>{v}{r.overdue && ' (逾期)'}</Typography.Text> },
    {
      title: '完成度', key: 'rate', width: 180,
      render: (_, r) => (
        <Space orientation="vertical" size={2} style={{ width: 150 }}>
          <Progress percent={Math.round(r.completion_rate * 100)} size="small" status={r.overdue ? 'exception' : undefined} />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.completed_count}/{r.target_total} 部门已完成</Typography.Text>
        </Space>
      ),
    },
    { title: '状态', dataIndex: 'status', width: 90, render: (v) => <Tag color={STATUS[v]?.color}>{STATUS[v]?.label}</Tag> },
    {
      title: '操作', key: 'op', width: 400,
      render: (_, r) => (
        <Space size={4} wrap>
          <Button size="small" type="primary" ghost icon={<FormOutlined />} onClick={() => goFill(r)}>去填报</Button>
          <Button size="small" icon={<BarChartOutlined />} onClick={() => setProgress({ ids: r.task_ids ?? [r.id], name: r.task_name })}>进度</Button>
          <Button size="small" icon={<NotificationOutlined />} loading={busyId === r.id} disabled={r.status === 'closed'} onClick={() => remind(r)}>催办</Button>
          <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(r)}>编辑</Button>
          {r.status === 'running' ? (
            <Popconfirm title="关闭该任务?" description="关闭后该任务停止收集填报(可再重开)。" okText="关闭" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => toggleStatus(r)}>
              <Button size="small" danger icon={<StopOutlined />} loading={busyId === r.id}>关闭</Button>
            </Popconfirm>
          ) : (
            <Button size="small" icon={<PlayCircleOutlined />} loading={busyId === r.id} onClick={() => toggleStatus(r)}>重开</Button>
          )}
          <Popconfirm title="删除该任务?" description="任务将从列表移除(已填报数据保留)。" okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => removeTask(r)}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />} loading={busyId === r.id} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title={<Space><Typography.Text strong>任务</Typography.Text><Typography.Text type="secondary" style={{ fontSize: 12 }}>表单 × 部门 × 周期 · 分部门统计完成度</Typography.Text></Space>}
      extra={
        <Space>
          <Select allowClear placeholder="按部门" style={{ width: 160 }} value={deptFilter} onChange={setDeptFilter}
            options={depts.map((d) => ({ value: d.folder_name, label: d.folder_name }))} />
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新建任务</Button>
        </Space>
      }
    >
      <Table rowKey="id" loading={!rows} dataSource={filtered} columns={columns} pagination={false} scroll={{ x: 'max-content' }} />

      <TaskCreateModal
        open={createOpen}
        forms={forms}
        depts={depts}
        onClose={() => setCreateOpen(false)}
        onCreated={load}
      />
      <TaskCreateModal
        open={!!editing}
        editing={editing}
        forms={forms}
        depts={depts}
        onClose={() => setEditing(null)}
        onCreated={load}
      />
      <TaskProgressDrawer
        open={!!progress}
        taskIds={progress?.ids ?? null}
        taskName={progress?.name ?? ''}
        onClose={() => setProgress(null)}
      />
    </Card>
  );
}
