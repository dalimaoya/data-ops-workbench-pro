import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Badge, Button, Card, DatePicker, Descriptions, Divider, Empty, Form, Input, Modal, Popconfirm, Segmented, Select, Space, Switch, Table, Tag, Typography, message,
} from 'antd';
import { CheckOutlined, CopyOutlined, EditOutlined, EyeOutlined, FileDoneOutlined, FileSearchOutlined, FileTextOutlined, PauseCircleOutlined, PlayCircleOutlined, PlusOutlined, ReloadOutlined, RollbackOutlined, SendOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import DetailDrawer, { WIDE_DETAIL_DRAWER_WIDTH } from '../../components/DetailDrawer';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import ProjectScopeSelector from '../../components/ProjectScopeSelector';
import { useProjectContext } from '../../context/ProjectContext';
import { buildProjectScopedEmptyText, formatProjectScopeLabel } from '../../utils/projectScopeFeedback';
import { listMaintenanceTables, type MaintenanceTable } from '../../api/dataMaintenance';
import {
  copyFormSubmissionAsDraft,
  createFormSubmission,
  createFormTask,
  createProjectForm,
  executeSubmissionWriteback,
  generateSubmissionWritebackPreview,
  getFormSubmission,
  getProjectForm,
  listFormSubmissions,
  listFormTasks,
  listProjectForms,
  prepareSubmissionWritebackBackup,
  reviewFormSubmission,
  submitFormSubmission,
  type FormSubmissionPeriodSummary,
  type FormSubmissionItem,
  type FormTaskItem,
  type ProjectFormItem,
  updateFormSubmission,
  updateFormTaskStatus,
} from '../../api/formFill';
import { ACTION_COLUMN_WIDTH, createTableLocale, renderTableTime, tableScroll } from '../../utils/tableUi';
import FormSchemaRenderer, { extractSchemaFormData, type FormSchema } from './FormSchemaRenderer';
import FormSubmissionPreview from './FormSubmissionPreview';

type TabKey = 'todo' | 'forms' | 'tasks' | 'submissions';
const FORM_FILL_SCOPE_ACTIONS = ['manage_form', 'fill', 'submit', 'approve', 'writeback'];
type SubmissionFilters = {
  task_id?: number;
  folder_id?: number;
  status?: string;
  statuses?: string[];
  submitter_user?: string;
  mine?: boolean;
  period_scope?: 'current' | 'backfill';
  period_key?: string;
};

const TAB_KEYS: TabKey[] = ['todo', 'forms', 'tasks', 'submissions'];
const STATUS_COLOR: Record<string, string> = {
  draft: 'default',
  enabled: 'green',
  running: 'blue',
  closed: 'default',
  submitted: 'processing',
  returned: 'orange',
  approved: 'green',
  written_back: 'purple',
  archived: 'default',
};

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  enabled: '启用',
  running: '进行中',
  closed: '已关闭',
  submitted: '已提交',
  returned: '已退回',
  approved: '已审核',
  written_back: '已回写',
  archived: '已归档',
};

const TASK_STATUS_ORDER = ['draft', 'submitted', 'returned', 'approved', 'written_back'];
const SUBMISSION_STATUS_OPTIONS = ['draft', 'submitted', 'returned', 'approved', 'written_back'].map(status => ({
  label: STATUS_LABEL[status] || status,
  value: status,
}));
const TASK_CYCLE_OPTIONS = [
  { label: '一次性', value: 'once' },
  { label: '每日', value: 'daily' },
  { label: '每周', value: 'weekly' },
  { label: '每月', value: 'monthly' },
];
const PERIOD_SCOPE_OPTIONS = [
  { label: '全部周期', value: 'all' },
  { label: '本期提交', value: 'current' },
  { label: '补填记录', value: 'backfill' },
];
const TASK_PERIOD_STATE_META: Record<string, { label: string; color: string }> = {
  open: { label: '本期开放', color: 'blue' },
  overdue: { label: '逾期补填', color: 'red' },
  closed: { label: '任务关闭', color: 'default' },
  draft: { label: '草稿任务', color: 'default' },
};

const TODO_STATUS_META: Record<string, { label: string; color: string; tone: string; action: string; priority: number }> = {
  returned: { label: '退回修订', color: 'orange', tone: '#fff7e6', action: '继续编辑', priority: 1 },
  draft: { label: '草稿待提交', color: 'default', tone: '#f8fafc', action: '继续编辑', priority: 2 },
  need_fill: { label: '待填写', color: 'blue', tone: '#e6f4ff', action: '去填写', priority: 3 },
  submitted: { label: '已提交', color: 'processing', tone: '#f0f9ff', action: '查看详情', priority: 4 },
  approved: { label: '已审核', color: 'green', tone: '#f6ffed', action: '查看详情', priority: 5 },
  written_back: { label: '已完成', color: 'purple', tone: '#f9f0ff', action: '查看详情', priority: 6 },
  closed: { label: '已关闭', color: 'default', tone: '#f5f5f5', action: '查看任务', priority: 7 },
};

const latestSubmissionTime = (item?: FormSubmissionItem | null) => {
  const value = item?.submitted_at || item?.updated_at || item?.created_at;
  if (!value) return 0;
  const timestamp = new Date(value).getTime();
  return Number.isNaN(timestamp) ? 0 : timestamp;
};

const isSubmissionInTaskPeriod = (submission: FormSubmissionItem, task?: FormTaskItem | null) => {
  if (!task?.current_period_start || !task?.current_period_end) return true;
  const activity = latestSubmissionTime(submission);
  if (!activity) return false;
  return activity >= new Date(task.current_period_start).getTime()
    && activity < new Date(task.current_period_end).getTime();
};

const taskHasAction = (task: FormTaskItem | null | undefined, action: string) => (
  !!task?.effective_actions?.includes(action)
);

const canCreateSubmissionForTask = (task: FormTaskItem | null | undefined) => (
  !!task && task.status === 'running' && (taskHasAction(task, 'fill') || taskHasAction(task, 'submit'))
);

const canSaveDraftForTask = (task: FormTaskItem | null | undefined) => (
  !!task && task.status === 'running' && taskHasAction(task, 'fill')
);

const canSubmitForTask = (task: FormTaskItem | null | undefined) => (
  !!task && task.status === 'running' && taskHasAction(task, 'submit')
);

const parseNumberParam = (value: string | null): number | undefined => {
  if (!value) return undefined;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
};

const parseBoolParam = (value: string | null): boolean | undefined => {
  if (!value) return undefined;
  return ['1', 'true', 'yes'].includes(value.toLowerCase()) ? true : undefined;
};

const parseTabParam = (value: string | null): TabKey => (
  TAB_KEYS.includes(value as TabKey) ? value as TabKey : 'todo'
);

const parseSubmissionFiltersFromParams = (params: URLSearchParams): SubmissionFilters => normalizeSubmissionFilters({
  task_id: parseNumberParam(params.get('task_id')),
  folder_id: parseNumberParam(params.get('folder_id')),
  status: params.get('status') || undefined,
  statuses: (params.get('statuses') || '').split(',').map(item => item.trim()).filter(Boolean),
  submitter_user: params.get('submitter_user') || undefined,
  mine: parseBoolParam(params.get('mine')),
  period_scope: params.get('period_scope') as SubmissionFilters['period_scope'] || undefined,
  period_key: params.get('period_key') || undefined,
});

const buildFormFillSearchParams = (tab: TabKey, filters: SubmissionFilters): URLSearchParams => {
  const params = new URLSearchParams();
  params.set('tab', tab);
  const normalized = normalizeSubmissionFilters(filters);
  if (normalized.task_id) params.set('task_id', String(normalized.task_id));
  if (normalized.folder_id) params.set('folder_id', String(normalized.folder_id));
  if (tab === 'submissions') {
    if (normalized.status) params.set('status', normalized.status);
    if (normalized.statuses?.length) params.set('statuses', normalized.statuses.join(','));
    if (normalized.submitter_user) params.set('submitter_user', normalized.submitter_user);
    if (normalized.mine) params.set('mine', '1');
    if (normalized.period_scope) params.set('period_scope', normalized.period_scope);
    if (normalized.period_key) params.set('period_key', normalized.period_key);
  }
  return params;
};

const normalizeSubmissionFilters = (filters: SubmissionFilters): SubmissionFilters => {
  const next: SubmissionFilters = { ...filters };
  if (next.status) {
    delete next.statuses;
  } else if (next.statuses?.length) {
    next.statuses = next.statuses.filter(Boolean);
  } else {
    delete next.statuses;
  }
  if (!next.mine) delete next.mine;
  if (!next.submitter_user?.trim()) delete next.submitter_user;
  if (!next.period_scope) delete next.period_scope;
  if (!next.period_key) delete next.period_key;
  return next;
};

function errorMessage(err: any, fallback: string) {
  const detail = err?.response?.data?.detail;
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map(item => item?.msg || item?.message || JSON.stringify(item)).join('；') || fallback;
  }
  return detail?.msg || detail?.message || fallback;
}

export default function FormFillPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const searchParamString = searchParams.toString();
  const urlTaskId = parseNumberParam(searchParams.get('task_id'));
  const { user } = useAuth();
  const {
    projectId,
    folderId,
    folders,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions,
    setProjectScope,
    hasProjectAction,
  } = useProjectContext();

  const [activeTab, setActiveTab] = useState<TabKey>(() => parseTabParam(searchParams.get('tab')));
  const [forms, setForms] = useState<ProjectFormItem[]>([]);
  const [tasks, setTasks] = useState<FormTaskItem[]>([]);
  const [submissions, setSubmissions] = useState<FormSubmissionItem[]>([]);
  const [submissionPeriodSummary, setSubmissionPeriodSummary] = useState<FormSubmissionPeriodSummary | null>(null);
  const [todoSubmissions, setTodoSubmissions] = useState<FormSubmissionItem[]>([]);
  const [pendingReviewSubmissions, setPendingReviewSubmissions] = useState<FormSubmissionItem[]>([]);
  const [pendingReviewPeriodSummary, setPendingReviewPeriodSummary] = useState<FormSubmissionPeriodSummary | null>(null);
  const [tables, setTables] = useState<MaintenanceTable[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formModalOpen, setFormModalOpen] = useState(false);
  const [taskModalOpen, setTaskModalOpen] = useState(false);
  const [submissionModalOpen, setSubmissionModalOpen] = useState(false);
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [detailModalOpen, setDetailModalOpen] = useState(false);
  const [reviewAction, setReviewAction] = useState<'approve' | 'return'>('approve');
  const [reviewTarget, setReviewTarget] = useState<FormSubmissionItem | null>(null);
  const [reviewDetail, setReviewDetail] = useState<FormSubmissionItem | null>(null);
  const [detailTarget, setDetailTarget] = useState<FormSubmissionItem | null>(null);
  const [submissionTask, setSubmissionTask] = useState<FormTaskItem | null>(null);
  const [submissionSchema, setSubmissionSchema] = useState<FormSchema | null>(null);
  const [submissionMode, setSubmissionMode] = useState<'create' | 'edit'>('create');
  const [editingSubmission, setEditingSubmission] = useState<FormSubmissionItem | null>(null);
  const [submissionFilters, setSubmissionFilters] = useState<SubmissionFilters>(() => parseSubmissionFiltersFromParams(searchParams));
  const [taskDrawerOpen, setTaskDrawerOpen] = useState(false);
  const [taskDetail, setTaskDetail] = useState<FormTaskItem | null>(null);
  const [taskDetailSubmissions, setTaskDetailSubmissions] = useState<FormSubmissionItem[]>([]);
  const [taskDetailPeriodSummary, setTaskDetailPeriodSummary] = useState<FormSubmissionPeriodSummary | null>(null);
  const [taskDetailLoading, setTaskDetailLoading] = useState(false);
  const [formForm] = Form.useForm();
  const [taskForm] = Form.useForm();
  const [submissionForm] = Form.useForm();
  const [reviewForm] = Form.useForm();

  const folderOptions = useMemo(() => folders.map(folder => ({
    label: folder.path === '/' ? folder.folder_name : folder.path,
    value: folder.id,
  })), [folders]);

  const tableOptions = useMemo(() => tables.map(table => ({
    label: `${table.table_alias || table.table_name}（${table.table_name}）`,
    value: table.id,
  })), [tables]);

  const formOptions = useMemo(() => forms.map(item => ({
    label: item.form_name,
    value: item.id,
  })), [forms]);

  const taskOptions = useMemo(() => tasks.map(item => ({
    label: item.task_name,
    value: item.id,
  })), [tasks]);
  const submissionPeriodOptions = useMemo(() => (submissionPeriodSummary?.periods || []).map(item => ({
    label: `${item.period_label}（${item.total}）`,
    value: item.period_key,
  })), [submissionPeriodSummary]);
  const runningTaskOptions = useMemo(() => tasks
    .filter(canCreateSubmissionForTask)
    .map(item => ({
      label: item.task_name,
      value: item.id,
    })), [tasks]);
  const formScopeActions = useMemo(() => (
    effectiveActions.filter(action => FORM_FILL_SCOPE_ACTIONS.includes(action))
  ), [effectiveActions]);
  const scopeLabel = formatProjectScopeLabel(projectId, folderId, currentProject, currentFolder);
  const formNoPermissionText = `当前账号在${scopeLabel}暂无填报授权，可联系管理员在“项目权限”中授予填报、提交、审核、回写或表单管理动作。`;
  const getFormFillEmptyText = (fallbackText: string) => buildProjectScopedEmptyText({
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions: formScopeActions,
    fallbackText,
    noPermissionText: formNoPermissionText,
  });

  const submissionFolderOptions = useMemo(() => {
    const targetIds = submissionTask?.target_folder_ids || [];
    if (!targetIds.length) return folderOptions;
    return folderOptions.filter(option => targetIds.includes(Number(option.value)));
  }, [folderOptions, submissionTask]);
  const submissionFilterFolderOptions = useMemo(() => (
    folderId ? folderOptions.filter(option => Number(option.value) === Number(folderId)) : folderOptions
  ), [folderId, folderOptions]);

  const formNameById = useMemo(() => new Map(forms.map(item => [item.id, item.form_name])), [forms]);
  const taskNameById = useMemo(() => new Map(tasks.map(item => [item.id, item.task_name])), [tasks]);
  const taskById = useMemo(() => new Map(tasks.map(item => [item.id, item])), [tasks]);
  const currentPeriodTodoSubmissions = useMemo(() => (
    todoSubmissions.filter(item => isSubmissionInTaskPeriod(item, taskById.get(item.task_id)))
  ), [taskById, todoSubmissions]);
  const taskDetailStatusCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    taskDetailSubmissions.forEach((item) => {
      counts[item.status] = (counts[item.status] || 0) + 1;
    });
    return counts;
  }, [taskDetailSubmissions]);
  const taskDetailLatestSubmissionAt = useMemo(() => (
    taskDetailSubmissions
      .map(item => item.submitted_at || item.updated_at || item.created_at)
      .filter(Boolean)
      .sort()
      .reverse()[0] || null
  ), [taskDetailSubmissions]);

  const folderLabel = (id?: number | null) => {
    if (!id) return '-';
    const folder = folders.find(item => item.id === id);
    return folder?.path === '/' ? folder.folder_name : folder?.path || `#${id}`;
  };

  const renderStatus = (status: string) => (
    <Tag color={STATUS_COLOR[status] || 'default'}>{STATUS_LABEL[status] || status}</Tag>
  );

  const renderTaskPeriod = (record: FormTaskItem) => {
    const meta = TASK_PERIOD_STATE_META[record.current_period_state || 'open'] || TASK_PERIOD_STATE_META.open;
    return (
      <Space size={4} wrap>
        <Tag color={record.current_period_overdue ? 'red' : 'blue'}>{record.current_period_label || record.cycle_type || '-'}</Tag>
        <Tag color={meta.color}>{meta.label}</Tag>
        {record.current_due_at ? <Typography.Text type="secondary">{renderTableTime(record.current_due_at)}</Typography.Text> : null}
      </Space>
    );
  };

  const renderSubmissionPeriod = (record: FormSubmissionItem) => (
    <Space size={4} wrap>
      <Tag color={record.is_current_period_submission === false ? 'orange' : 'blue'}>
        {record.submission_period_label || '-'}
      </Tag>
      {record.is_current_period_submission === false ? <Tag color="orange">补填</Tag> : null}
    </Space>
  );

  const canManageTask = (record?: FormTaskItem | null) => !!record?.effective_actions?.includes('manage_form');
  const isTaskRunning = (taskId?: number | null) => taskId ? taskById.get(taskId)?.status === 'running' : false;
  const submissionHasAction = (record: FormSubmissionItem, action: string) => !!record.effective_actions?.includes(action);
  const isOwnSubmission = (record: FormSubmissionItem) => record.submitter_user === user?.username;
  const canEditSubmission = (record: FormSubmissionItem) => (
    isOwnSubmission(record)
    && submissionHasAction(record, 'fill')
    && ['draft', 'returned'].includes(record.status)
    && isTaskRunning(record.task_id)
  );
  const canSubmitSubmissionRecord = (record: FormSubmissionItem) => (
    isOwnSubmission(record)
    && submissionHasAction(record, 'submit')
    && ['draft', 'returned'].includes(record.status)
    && isTaskRunning(record.task_id)
  );
  const canCopySubmissionRecord = (record: FormSubmissionItem) => (
    submissionHasAction(record, 'fill') && isTaskRunning(record.task_id)
  );
  const canReviewSubmissionRecord = (record: FormSubmissionItem) => (
    submissionHasAction(record, 'approve') && record.status === 'submitted'
  );
  const canWritebackSubmissionRecord = (record: FormSubmissionItem) => (
    submissionHasAction(record, 'writeback') && record.status === 'approved'
  );

  const todoTaskCards = useMemo(() => {
    const grouped = new Map<number, FormSubmissionItem[]>();
    currentPeriodTodoSubmissions.forEach((item) => {
      const next = grouped.get(item.task_id) || [];
      next.push(item);
      grouped.set(item.task_id, next);
    });
    return tasks
      .map((task) => {
        const mine = (grouped.get(task.id) || [])
          .slice()
          .sort((a, b) => latestSubmissionTime(b) - latestSubmissionTime(a));
        const latest = mine[0] || null;
        const statusKey = task.status === 'closed'
          ? 'closed'
          : latest?.status || (task.status === 'running' ? 'need_fill' : task.status);
        const meta = TODO_STATUS_META[statusKey] || {
          label: STATUS_LABEL[statusKey] || statusKey,
          color: STATUS_COLOR[statusKey] || 'default',
          tone: '#f8fafc',
          action: '查看任务',
          priority: 8,
        };
        return { task, latest, statusKey, meta, mineCount: mine.length };
      })
      .filter(item => canCreateSubmissionForTask(item.task) || item.latest)
      .sort((a, b) => (
        a.meta.priority - b.meta.priority
        || latestSubmissionTime(b.latest) - latestSubmissionTime(a.latest)
        || b.task.id - a.task.id
      ));
  }, [tasks, currentPeriodTodoSubmissions]);

  const todoUrgentCount = useMemo(() => (
    todoTaskCards.filter(item => ['need_fill', 'draft', 'returned'].includes(item.statusKey)).length
  ), [todoTaskCards]);

  const todoSubmittedCount = useMemo(() => (
    currentPeriodTodoSubmissions.filter(item => item.status === 'submitted').length
  ), [currentPeriodTodoSubmissions]);

  const todoCompletedCount = useMemo(() => (
    currentPeriodTodoSubmissions.filter(item => ['approved', 'written_back'].includes(item.status)).length
  ), [currentPeriodTodoSubmissions]);

  const visiblePendingReviewSubmissions = useMemo(() => (
    hasProjectAction('approve') ? pendingReviewSubmissions : []
  ), [hasProjectAction, pendingReviewSubmissions]);

  const pendingReviewBackfillCount = pendingReviewPeriodSummary?.backfill_count || 0;
  const todoSummaryItems = useMemo(() => {
    const items = [
      { key: 'todo', label: '待处理任务', value: todoUrgentCount, color: '#1677ff', background: '#e6f4ff' },
      { key: 'submitted', label: '我的待审核', value: todoSubmittedCount, color: '#08979c', background: '#e6fffb' },
      { key: 'review', label: '待我审核', value: visiblePendingReviewSubmissions.length, color: '#d46b08', background: '#fff7e6' },
      { key: 'done', label: '已审核/回写', value: todoCompletedCount, color: '#389e0d', background: '#f6ffed' },
    ];
    if (hasProjectAction('approve')) {
      items.splice(3, 0, {
        key: 'reviewBackfill',
        label: '补填待审',
        value: pendingReviewBackfillCount,
        color: '#d46b08',
        background: '#fff7e6',
      });
    }
    return items;
  }, [
    hasProjectAction,
    pendingReviewBackfillCount,
    todoCompletedCount,
    todoSubmittedCount,
    todoUrgentCount,
    visiblePendingReviewSubmissions.length,
  ]);

  const fetchData = async (filters: SubmissionFilters = submissionFilters) => {
    if (!projectId) return;
    const normalizedFilters = normalizeSubmissionFilters(filters);
    const submissionParams: Record<string, unknown> = {
      project_id: projectId,
      folder_id: folderId ?? normalizedFilters.folder_id,
    };
    if (normalizedFilters.task_id) submissionParams.task_id = normalizedFilters.task_id;
    if (normalizedFilters.status) submissionParams.status = normalizedFilters.status;
    if (normalizedFilters.statuses?.length) submissionParams.statuses = normalizedFilters.statuses.join(',');
    if (normalizedFilters.submitter_user?.trim()) submissionParams.submitter_user = normalizedFilters.submitter_user.trim();
    if (normalizedFilters.period_scope) submissionParams.period_scope = normalizedFilters.period_scope;
    if (normalizedFilters.period_key) submissionParams.period_key = normalizedFilters.period_key;
    if (normalizedFilters.mine) submissionParams.mine = true;
    setLoading(true);
    try {
      const scopedParams: Record<string, unknown> = { project_id: projectId };
      if (folderId) scopedParams.folder_id = folderId;
      const [formRes, taskRes, submissionRes, todoSubmissionRes, pendingReviewRes, tableRes] = await Promise.all([
        listProjectForms({ project_id: projectId, folder_id: folderId }),
        listFormTasks({ project_id: projectId, folder_id: folderId }),
        listFormSubmissions(submissionParams),
        listFormSubmissions({ ...scopedParams, mine: true }),
        listFormSubmissions({ ...scopedParams, status: 'submitted' }),
        listMaintenanceTables({ project_id: projectId, page: 1, page_size: 100 }),
      ]);
      setForms(formRes.data.items || []);
      setTasks(taskRes.data.items || []);
      setSubmissions(submissionRes.data.items || []);
      setSubmissionPeriodSummary(submissionRes.data.period_summary || null);
      setTodoSubmissions(todoSubmissionRes.data.items || []);
      setPendingReviewSubmissions(pendingReviewRes.data.items || []);
      setPendingReviewPeriodSummary(pendingReviewRes.data.period_summary || null);
      setTables(tableRes.data.items || []);
    } catch (err: any) {
      message.error(errorMessage(err, '加载填报数据失败'));
    } finally {
      setLoading(false);
    }
  };

  const syncViewUrl = (tab: TabKey, filters: SubmissionFilters = submissionFilters, options?: { replace?: boolean }) => {
    setSearchParams(buildFormFillSearchParams(tab, filters), { replace: options?.replace ?? false });
  };

  const switchTab = (tab: TabKey, filters: SubmissionFilters = submissionFilters) => {
    setActiveTab(tab);
    syncViewUrl(tab, filters);
  };

  useEffect(() => {
    const nextFilters = parseSubmissionFiltersFromParams(searchParams);
    const nextTab = parseTabParam(searchParams.get('tab'));
    setActiveTab(nextTab);
    setSubmissionFilters(nextFilters);
    fetchData(nextFilters);
  }, [projectId, folderId, searchParamString]);

  const applySubmissionFilters = (patch: Partial<SubmissionFilters>) => {
    const nextFilters = normalizeSubmissionFilters({
      ...submissionFilters,
      ...patch,
      ...(Object.prototype.hasOwnProperty.call(patch, 'status') ? { statuses: undefined } : {}),
      ...(Object.prototype.hasOwnProperty.call(patch, 'statuses') ? { status: undefined } : {}),
    });
    setActiveTab('submissions');
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const resetSubmissionFilters = () => {
    const nextFilters: SubmissionFilters = {};
    setActiveTab('submissions');
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const focusTaskSubmissions = (record: FormTaskItem) => {
    const nextFilters = normalizeSubmissionFilters({
      ...submissionFilters,
      task_id: record.id,
      folder_id: undefined,
    });
    setActiveTab('submissions');
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const focusTaskPendingReview = (record: FormTaskItem) => {
    const nextFilters = normalizeSubmissionFilters({
      ...submissionFilters,
      task_id: record.id,
      folder_id: undefined,
      mine: false,
      status: 'submitted',
      statuses: undefined,
    });
    setActiveTab('submissions');
    setTaskDrawerOpen(false);
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const focusPendingReview = () => {
    const nextFilters = normalizeSubmissionFilters({
      ...submissionFilters,
      mine: false,
      status: 'submitted',
      statuses: undefined,
    });
    setActiveTab('submissions');
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const focusSubmissionRecords = (filters: SubmissionFilters) => {
    const nextFilters = normalizeSubmissionFilters(filters);
    setActiveTab('submissions');
    setTaskDrawerOpen(false);
    setSubmissionFilters(nextFilters);
    syncViewUrl('submissions', nextFilters);
  };

  const handleTodoSummaryClick = (key: string) => {
    if (key === 'todo') {
      switchTab('todo');
      return;
    }
    if (key === 'submitted') {
      focusSubmissionRecords({ mine: true, status: 'submitted' });
      return;
    }
    if (key === 'review') {
      focusSubmissionRecords({ status: 'submitted' });
      return;
    }
    if (key === 'reviewBackfill') {
      focusSubmissionRecords({ status: 'submitted', period_scope: 'backfill' });
      return;
    }
    if (key === 'done') {
      focusSubmissionRecords({ mine: true, statuses: ['approved', 'written_back'] });
    }
  };

  const loadTaskDetailSubmissions = async (record: FormTaskItem) => {
    if (!projectId) return;
    setTaskDetailLoading(true);
    try {
      const params: Record<string, unknown> = {
        project_id: projectId,
        task_id: record.id,
      };
      if (folderId) params.folder_id = folderId;
      const res = await listFormSubmissions(params);
      setTaskDetailSubmissions(res.data.items || []);
      setTaskDetailPeriodSummary(res.data.period_summary || null);
    } catch (err: any) {
      message.error(errorMessage(err, '加载任务提交记录失败'));
    } finally {
      setTaskDetailLoading(false);
    }
  };

  const openTaskDetail = (record: FormTaskItem, options?: { syncUrl?: boolean }) => {
    setActiveTab('tasks');
    setTaskDetail(record);
    setTaskDetailSubmissions([]);
    setTaskDetailPeriodSummary(null);
    setTaskDrawerOpen(true);
    if (options?.syncUrl !== false) {
      syncViewUrl('tasks', { task_id: record.id });
    }
    loadTaskDetailSubmissions(record);
  };

  const closeTaskDetail = () => {
    setTaskDrawerOpen(false);
    setTaskDetail(null);
    setTaskDetailSubmissions([]);
    setTaskDetailPeriodSummary(null);
    if (activeTab === 'tasks' && urlTaskId) {
      syncViewUrl('tasks', { ...submissionFilters, task_id: undefined }, { replace: true });
    }
  };

  useEffect(() => {
    if (activeTab !== 'tasks' || !urlTaskId || !tasks.length) return;
    if (taskDrawerOpen && taskDetail?.id === urlTaskId) return;
    const target = tasks.find(item => item.id === urlTaskId);
    if (target) openTaskDetail(target, { syncUrl: false });
  }, [activeTab, urlTaskId, tasks, taskDrawerOpen, taskDetail?.id]);

  const openCreateForm = () => {
    formForm.setFieldsValue({
      folder_id: folderId,
      status: 'enabled',
      submit_mode: 'review_writeback',
      form_type: 'single_table',
    });
    setFormModalOpen(true);
  };

  const handleCreateForm = async () => {
    if (!projectId) return;
    try {
      const values = await formForm.validateFields();
      setSaving(true);
      await createProjectForm({
        project_id: projectId,
        folder_id: values.folder_id,
        table_config_id: values.table_config_id,
        form_name: values.form_name,
        form_type: values.form_type,
        status: values.status,
        submit_mode: values.submit_mode,
        remark: values.remark,
      });
      message.success('填报表单已创建');
      setFormModalOpen(false);
      formForm.resetFields();
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '创建填报表单失败'));
    } finally {
      setSaving(false);
    }
  };

  const openCreateTask = () => {
    taskForm.setFieldsValue({
      target_folder_ids: folderId ? [folderId] : [],
      status: 'running',
      cycle_type: 'once',
      submit_policy: 'per_folder',
    });
    setTaskModalOpen(true);
  };

  const handleCreateTask = async () => {
    try {
      const values = await taskForm.validateFields();
      setSaving(true);
      await createFormTask({
        form_id: values.form_id,
        task_name: values.task_name,
        target_folder_ids: values.target_folder_ids,
        status: values.status,
        cycle_type: values.cycle_type,
        due_at: values.due_at ? values.due_at.toISOString() : null,
        submit_policy: values.submit_policy,
        remark: values.remark,
      });
      message.success('填报任务已创建');
      setTaskModalOpen(false);
      taskForm.resetFields();
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '创建填报任务失败'));
    } finally {
      setSaving(false);
    }
  };

  const loadSubmissionSchema = async (
    taskId?: number,
    options?: { folderId?: number | null; data?: Record<string, unknown> },
  ) => {
    const task = tasks.find(item => item.id === taskId) || null;
    setSubmissionTask(task);
    setSubmissionSchema(null);
    if (!task) return;
    const defaultFolder = options?.folderId ?? (task.target_folder_ids.includes(Number(folderId))
      ? folderId
      : task.target_folder_ids[0]);
    submissionForm.setFieldsValue({
      folder_id: defaultFolder,
      data: options?.data || {},
    });
    try {
      const res = await getProjectForm(task.form_id);
      setSubmissionSchema((res.data.form_schema || null) as FormSchema | null);
    } catch (err: any) {
      message.error(errorMessage(err, '加载填报表单结构失败'));
    }
  };

  const closeSubmissionModal = () => {
    setSubmissionModalOpen(false);
    setSubmissionMode('create');
    setEditingSubmission(null);
    setSubmissionTask(null);
    setSubmissionSchema(null);
    submissionForm.resetFields();
  };

  const openCreateSubmission = () => {
    const defaultTask = tasks.find(canSubmitForTask) || tasks.find(canCreateSubmissionForTask);
    if (!defaultTask) {
      message.warning('当前账号暂无可填报的进行中任务');
      return;
    }
    setSubmissionMode('create');
    setEditingSubmission(null);
    submissionForm.setFieldsValue({
      task_id: defaultTask?.id,
      folder_id: folderId,
      submit: canSubmitForTask(defaultTask),
      data: {},
    });
    loadSubmissionSchema(defaultTask.id);
    setSubmissionModalOpen(true);
  };

  const openCreateSubmissionForTask = (task: FormTaskItem) => {
    if (!canCreateSubmissionForTask(task)) {
      message.warning('当前账号无权在该任务下新增提交');
      return;
    }
    const defaultFolder = task.target_folder_ids.includes(Number(folderId))
      ? Number(folderId)
      : task.target_folder_ids[0] || folderId;
    setSubmissionMode('create');
    setEditingSubmission(null);
    submissionForm.setFieldsValue({
      task_id: task.id,
      folder_id: defaultFolder,
      submit: canSubmitForTask(task),
      data: {},
    });
    loadSubmissionSchema(task.id, { folderId: defaultFolder, data: {} });
    setSubmissionModalOpen(true);
  };

  const openEditSubmission = async (record: FormSubmissionItem) => {
    if (!['draft', 'returned'].includes(record.status)) return;
    if (!isTaskRunning(record.task_id)) {
      message.warning('填报任务未进行中，不能编辑或提交');
      return;
    }
    try {
      setSaving(true);
      const res = await getFormSubmission(record.id);
      const detail = res.data;
      const task = tasks.find(item => item.id === detail.task_id) || null;
      if (!task) {
        message.error('当前填报任务不可见，无法编辑该提交');
        return;
      }
      setSubmissionMode('edit');
      setEditingSubmission(detail);
      setSubmissionTask(task);
      setSubmissionSchema((detail.form_schema || null) as FormSchema | null);
      submissionForm.setFieldsValue({
        task_id: detail.task_id,
        folder_id: detail.folder_id,
        submit: false,
        data: detail.data || {},
      });
      setSubmissionModalOpen(true);
    } catch (err: any) {
      message.error(errorMessage(err, '加载填报提交失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveSubmission = async (options?: { continueAdd?: boolean }) => {
    try {
      const values = await submissionForm.validateFields();
      const data = extractSchemaFormData(values, submissionSchema);
      const selectedTask = tasks.find(item => item.id === values.task_id) || null;
      if (submissionMode === 'edit' && editingSubmission) {
        if (!canEditSubmission(editingSubmission)) {
          message.warning('当前账号无权编辑该填报记录');
          return;
        }
        if (values.submit && !canSubmitSubmissionRecord(editingSubmission)) {
          message.warning('当前账号无权提交该记录');
          return;
        }
      } else {
        if (!canCreateSubmissionForTask(selectedTask)) {
          message.warning('当前账号暂无可填报的进行中任务');
          return;
        }
        if (values.submit && !canSubmitForTask(selectedTask)) {
          message.warning('当前账号无权直接提交该任务，可先保存为草稿');
          return;
        }
        if (!values.submit && !canSaveDraftForTask(selectedTask)) {
          message.warning('当前账号无权保存该任务草稿');
          return;
        }
      }
      setSaving(true);
      if (submissionMode === 'edit' && editingSubmission) {
        await updateFormSubmission(editingSubmission.id, { data });
        if (values.submit) {
          await submitFormSubmission(editingSubmission.id);
          message.success('填报数据已重新提交');
        } else {
          message.success('填报数据已更新为草稿');
        }
      } else {
        await createFormSubmission(values.task_id, {
          folder_id: values.folder_id,
          data,
          submit: values.submit,
        });
        message.success(values.submit ? '填报数据已提交' : '填报草稿已保存');
      }
      if (options?.continueAdd && submissionMode === 'create') {
        submissionForm.setFieldsValue({
          task_id: values.task_id,
          folder_id: values.folder_id,
          submit: values.submit,
          data: {},
        });
      } else {
        closeSubmissionModal();
      }
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '保存填报数据失败'));
    } finally {
      setSaving(false);
    }
  };

  const openReview = async (record: FormSubmissionItem, action: 'approve' | 'return') => {
    if (!canReviewSubmissionRecord(record)) {
      message.warning('当前账号无权审核该提交');
      return;
    }
    setReviewTarget(record);
    setReviewDetail(null);
    setReviewAction(action);
    reviewForm.setFieldsValue({ comment: undefined });
    setReviewModalOpen(true);
    try {
      const res = await getFormSubmission(record.id);
      setReviewDetail(res.data);
    } catch (err: any) {
      message.error(errorMessage(err, '加载提交详情失败'));
    }
  };

  const openDetail = async (record: FormSubmissionItem) => {
    setDetailTarget(null);
    setDetailModalOpen(true);
    try {
      const res = await getFormSubmission(record.id);
      setDetailTarget(res.data);
    } catch (err: any) {
      message.error(errorMessage(err, '加载提交详情失败'));
    }
  };

  const handleWritebackPreview = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning('当前账号无权回写该提交');
      return;
    }
    try {
      setSaving(true);
      const res = await generateSubmissionWritebackPreview(record.id);
      message.success('回写预演已生成');
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '生成回写预演失败'));
    } finally {
      setSaving(false);
    }
  };

  const handlePrepareBackup = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning('当前账号无权生成该提交的回写前备份');
      return;
    }
    try {
      setSaving(true);
      const res = await prepareSubmissionWritebackBackup(record.id);
      message.success('回写前备份已生成');
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '生成回写前备份失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleExecuteWriteback = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning('当前账号无权执行该提交回写');
      return;
    }
    try {
      setSaving(true);
      const res = await executeSubmissionWriteback(record.id);
      message.success('填报回写已执行');
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '执行填报回写失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleSubmitExisting = async (record: FormSubmissionItem) => {
    if (!canSubmitSubmissionRecord(record)) {
      message.warning('当前账号无权提交该记录');
      return;
    }
    if (!isTaskRunning(record.task_id)) {
      message.warning('填报任务未进行中，不能提交');
      return;
    }
    try {
      setSaving(true);
      await submitFormSubmission(record.id);
      message.success('填报数据已提交');
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '提交填报数据失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleCopySubmission = async (record: FormSubmissionItem) => {
    if (!canCopySubmissionRecord(record)) {
      message.warning('当前账号无权复制该填报记录');
      return;
    }
    if (!isTaskRunning(record.task_id)) {
      message.warning('填报任务未进行中，不能复制为草稿');
      return;
    }
    try {
      setSaving(true);
      const res = await copyFormSubmissionAsDraft(record.id);
      message.success(`已复制为草稿：${res.data.submission_code}`);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, '复制填报草稿失败'));
    } finally {
      setSaving(false);
    }
  };

  const openWritebackLog = (record: FormSubmissionItem) => {
    if (!record.writeback_batch_no) return;
    navigate(`/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(record.writeback_batch_no)}`);
  };

  const handleTodoPrimaryAction = (item: { task: FormTaskItem; latest: FormSubmissionItem | null; statusKey: string }) => {
    if (item.latest && ['draft', 'returned'].includes(item.latest.status)) {
      openEditSubmission(item.latest);
      return;
    }
    if (item.latest) {
      openDetail(item.latest);
      return;
    }
    if (item.task.status === 'running') {
      openCreateSubmissionForTask(item.task);
      return;
    }
    openTaskDetail(item.task);
  };

  const handleReview = async () => {
    if (!reviewTarget) return;
    try {
      const values = await reviewForm.validateFields();
      setSaving(true);
      await reviewFormSubmission(reviewTarget.id, {
        action: reviewAction,
        comment: values.comment,
      });
      message.success(reviewAction === 'approve' ? '已审核通过' : '已退回填报');
      setReviewModalOpen(false);
      setReviewTarget(null);
      setReviewDetail(null);
      await fetchData();
      if (taskDetail) {
        await loadTaskDetailSubmissions(taskDetail);
      }
    } catch (err: any) {
      message.error(errorMessage(err, '审核填报失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleUpdateTaskStatus = async (record: FormTaskItem, status: 'running' | 'closed') => {
    try {
      setSaving(true);
      const res = await updateFormTaskStatus(record.id, { status });
      message.success(status === 'closed' ? '填报任务已关闭' : '填报任务已重开');
      if (taskDetail?.id === record.id) {
        setTaskDetail(res.data);
        await loadTaskDetailSubmissions(res.data);
      }
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, status === 'closed' ? '关闭填报任务失败' : '重开填报任务失败'));
    } finally {
      setSaving(false);
    }
  };

  const renderTaskStatusAction = (record: FormTaskItem) => {
    if (record.status === 'closed') {
      return (
        <Popconfirm
          title="重开填报任务"
          description="重开后填报员可继续新增、编辑草稿并提交。"
          okText="重开"
          cancelText="取消"
          disabled={!canManageTask(record)}
          onConfirm={() => handleUpdateTaskStatus(record, 'running')}
        >
          <Button
            size="small"
            icon={<PlayCircleOutlined />}
            disabled={!canManageTask(record)}
            loading={saving}
          >
            重开
          </Button>
        </Popconfirm>
      );
    }
    return (
      <Popconfirm
        title="关闭填报任务"
        description="关闭后填报员不能新增、编辑或提交草稿；已提交和已审核记录仍可继续审核、预演、备份和回写。"
        okText="关闭"
        cancelText="取消"
        disabled={!canManageTask(record)}
        onConfirm={() => handleUpdateTaskStatus(record, 'closed')}
      >
        <Button
          size="small"
          danger
          icon={<PauseCircleOutlined />}
          disabled={!canManageTask(record)}
          loading={saving}
        >
          关闭
        </Button>
      </Popconfirm>
    );
  };

  const formColumns = [
    { title: '表单名称', dataIndex: 'form_name', key: 'form_name', width: 180 },
    { title: '关联表', dataIndex: 'table_alias', key: 'table_alias', width: 180, render: (_: unknown, record: ProjectFormItem) => record.table_alias || record.table_name },
    { title: '目录', dataIndex: 'folder_id', key: 'folder_id', width: 180, render: folderLabel },
    { title: '状态', dataIndex: 'status', key: 'status', width: 100, render: renderStatus },
    { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 170, render: renderTableTime },
  ];

  const taskColumns = [
    { title: '任务名称', dataIndex: 'task_name', key: 'task_name', width: 180 },
    { title: '表单', dataIndex: 'form_name', key: 'form_name', width: 160 },
    { title: '填报范围', dataIndex: 'target_folder_ids', key: 'target_folder_ids', width: 240, render: (ids: number[]) => <Space size={4} wrap>{ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}</Space> },
    {
      title: '当前周期',
      key: 'current_period',
      width: 220,
      render: (_: unknown, record: FormTaskItem) => renderTaskPeriod(record),
    },
    {
      title: '提交数',
      dataIndex: 'submission_total',
      key: 'submission_total',
      width: 220,
      render: (_: unknown, record: FormTaskItem) => {
        const counts = record.submission_status_counts || {};
        const total = record.submission_total || 0;
        if (!total) return <Tag>0</Tag>;
        return (
          <Space size={4} wrap>
            <Tag color="blue">共 {total}</Tag>
            {TASK_STATUS_ORDER.filter(status => counts[status]).map(status => (
              <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
                {STATUS_LABEL[status] || status} {counts[status]}
              </Tag>
            ))}
          </Space>
        );
      },
    },
    { title: '状态', dataIndex: 'status', key: 'status', width: 100, render: renderStatus },
    { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 170, render: renderTableTime },
    {
      title: '操作',
      key: 'action',
      fixed: 'right' as const,
      width: 320,
      render: (_: unknown, record: FormTaskItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openTaskDetail(record)}>
            详情
          </Button>
          <Button size="small" onClick={() => focusTaskSubmissions(record)}>
            查看提交
          </Button>
          {renderTaskStatusAction(record)}
        </Space>
      ),
    },
  ];

  const submissionColumns = [
    { title: '提交编号', dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: '任务', dataIndex: 'task_name', key: 'task_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.task_name || taskNameById.get(record.task_id) || '-' },
    { title: '表单', dataIndex: 'form_name', key: 'form_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.form_name || formNameById.get(record.form_id) || '-' },
    { title: '提交人', dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: '填报范围', dataIndex: 'folder_id', key: 'folder_id', width: 180, render: folderLabel },
    { title: '所属周期', key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: '状态', dataIndex: 'status', key: 'status', width: 110, render: renderStatus },
    { title: '提交时间', dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    { title: '审核人', dataIndex: 'reviewed_by', key: 'reviewed_by', width: 120, render: (value?: string) => value || '-' },
    {
      title: '操作',
      key: 'action',
      fixed: 'right' as const,
      width: Math.max(ACTION_COLUMN_WIDTH, 700),
      render: (_: unknown, record: FormSubmissionItem) => (
        <Space size={4} wrap>
          <Button
            size="small"
            icon={<EyeOutlined />}
            onClick={() => openDetail(record)}
          >
            详情
          </Button>
          <Button
            size="small"
            icon={<EditOutlined />}
            disabled={!canEditSubmission(record)}
            loading={saving}
            onClick={() => openEditSubmission(record)}
          >
            编辑
          </Button>
          <Button
            size="small"
            icon={<CopyOutlined />}
            disabled={!canCopySubmissionRecord(record)}
            loading={saving}
            onClick={() => handleCopySubmission(record)}
          >
            复制
          </Button>
          <Popconfirm
            title="提交填报数据"
            description="将当前草稿或退回记录提交给审核人处理。"
            okText="提交"
            cancelText="取消"
            disabled={!canSubmitSubmissionRecord(record)}
            onConfirm={() => handleSubmitExisting(record)}
          >
            <Button
              size="small"
              icon={<SendOutlined />}
              disabled={!canSubmitSubmissionRecord(record)}
              loading={saving}
            >
              提交
            </Button>
          </Popconfirm>
          <Button
            size="small"
            icon={<FileSearchOutlined />}
            disabled={!canWritebackSubmissionRecord(record)}
            loading={saving}
            onClick={() => handleWritebackPreview(record)}
          >
            预演
          </Button>
          <Popconfirm
            title="生成回写前备份"
            description="将创建目标表备份，不写入真实业务表。"
            okText="生成"
            cancelText="取消"
            disabled={!canWritebackSubmissionRecord(record)}
            onConfirm={() => handlePrepareBackup(record)}
          >
            <Button
              size="small"
              icon={<FileDoneOutlined />}
              disabled={!canWritebackSubmissionRecord(record)}
              loading={saving}
            >
              备份
            </Button>
          </Popconfirm>
          <Popconfirm
            title="执行填报回写"
            description="将写入真实业务表，请确认已生成备份并核对预演结果。"
            okText="执行"
            cancelText="取消"
            disabled={!canWritebackSubmissionRecord(record)}
            onConfirm={() => handleExecuteWriteback(record)}
          >
            <Button
              size="small"
              danger
              icon={<CheckOutlined />}
              disabled={!canWritebackSubmissionRecord(record)}
              loading={saving}
            >
              回写
            </Button>
          </Popconfirm>
          <Button
            size="small"
            icon={<FileTextOutlined />}
            disabled={!record.writeback_batch_no}
            onClick={() => openWritebackLog(record)}
          >
            日志
          </Button>
          <Button
            size="small"
            icon={<CheckOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'approve')}
          >
            通过
          </Button>
          <Button
            size="small"
            icon={<RollbackOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'return')}
          >
            退回
          </Button>
        </Space>
      ),
    },
  ];

  const submissionFilterBar = (
    <Space wrap style={{ marginBottom: 12 }}>
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder="任务"
        style={{ width: 180 }}
        value={submissionFilters.task_id}
        options={taskOptions}
        onChange={(value) => applySubmissionFilters({ task_id: value })}
      />
      <Select
        allowClear
        placeholder="状态"
        style={{ width: 140 }}
        value={submissionFilters.status}
        options={SUBMISSION_STATUS_OPTIONS}
        onChange={(value) => applySubmissionFilters({ status: value })}
      />
      {submissionFilters.statuses?.length ? (
        <Space size={4} wrap>
          {submissionFilters.statuses.map(status => (
            <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
              {STATUS_LABEL[status] || status}
            </Tag>
          ))}
          <Button size="small" onClick={() => applySubmissionFilters({ statuses: undefined })}>
            清除状态组
          </Button>
        </Space>
      ) : null}
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder="填报范围"
        style={{ width: 180 }}
        value={submissionFilters.folder_id}
        options={submissionFilterFolderOptions}
        disabled={!!folderId}
        onChange={(value) => applySubmissionFilters({ folder_id: value })}
      />
      <Select
        placeholder="周期口径"
        style={{ width: 140 }}
        value={submissionFilters.period_scope || 'all'}
        options={PERIOD_SCOPE_OPTIONS}
        onChange={(value) => applySubmissionFilters({
          period_scope: value === 'all' ? undefined : value as SubmissionFilters['period_scope'],
        })}
      />
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder="所属周期"
        style={{ width: 180 }}
        value={submissionFilters.period_key}
        options={submissionPeriodOptions}
        onChange={(value) => applySubmissionFilters({ period_key: value })}
      />
      <Input
        allowClear
        placeholder="提交人"
        style={{ width: 160 }}
        value={submissionFilters.submitter_user}
        onChange={(event) => applySubmissionFilters({ submitter_user: event.target.value || undefined })}
      />
      <Space size={6}>
        <span>我的填报</span>
        <Switch
          checked={!!submissionFilters.mine}
          onChange={(checked) => applySubmissionFilters({ mine: checked })}
        />
      </Space>
      <Button onClick={focusPendingReview}>待审核</Button>
      <Button onClick={resetSubmissionFilters}>重置</Button>
    </Space>
  );

  const renderPeriodLedger = (
    summary: FormSubmissionPeriodSummary | null,
    options?: {
      title?: string;
      description?: string;
      onScope?: (scope?: SubmissionFilters['period_scope']) => void;
      onPeriod?: (periodKey: string) => void;
    },
  ) => {
    if (!summary) return null;
    const onScope = options?.onScope || ((scope?: SubmissionFilters['period_scope']) => (
      applySubmissionFilters({ period_scope: scope, period_key: undefined })
    ));
    const onPeriod = options?.onPeriod || ((periodKey: string) => applySubmissionFilters({ period_key: periodKey }));
    return (
      <div
        style={{
          border: '1px solid #e5e7eb',
          borderRadius: 8,
          padding: 12,
          marginBottom: 12,
          background: '#fafafa',
        }}
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
            <Space direction="vertical" size={0}>
              <Typography.Text strong>{options?.title || '周期台账'}</Typography.Text>
              <Typography.Text type="secondary">
                {options?.description || '当前筛选范围内的提交周期分布，补填记录按提交所属周期归档。'}
              </Typography.Text>
            </Space>
            <Space wrap>
              <Button size="small" onClick={() => onScope(undefined)}>
                全部 {summary.total || 0}
              </Button>
              <Button size="small" onClick={() => onScope('current')}>
                本期 {summary.current_period_count || 0}
              </Button>
              <Button size="small" danger onClick={() => onScope('backfill')}>
                补填 {summary.backfill_count || 0}
              </Button>
            </Space>
          </div>
          <Space wrap>
            {(summary.periods || []).slice(0, 8).map(item => (
              <Tag
                key={item.period_key}
                color={item.backfill_count ? 'orange' : 'blue'}
                style={{ cursor: 'pointer', padding: '4px 8px' }}
                onClick={() => onPeriod(item.period_key)}
              >
                {item.period_label}：{item.total}
                {item.backfill_count ? ` / 补填 ${item.backfill_count}` : ''}
              </Tag>
            ))}
            {summary.periods?.length ? null : <Tag>暂无周期记录</Tag>}
            {summary.latest_activity_at ? (
              <Typography.Text type="secondary">
                最近提交：{renderTableTime(summary.latest_activity_at)}
              </Typography.Text>
            ) : null}
          </Space>
        </Space>
      </div>
    );
  };

  const submissionPeriodLedger = renderPeriodLedger(submissionPeriodSummary);

  const taskDetailSubmissionColumns = [
    { title: '提交编号', dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: '提交人', dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: '填报范围', dataIndex: 'folder_id', key: 'folder_id', width: 160, render: folderLabel },
    { title: '所属周期', key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: '状态', dataIndex: 'status', key: 'status', width: 110, render: renderStatus },
    { title: '提交时间', dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    { title: '审核人', dataIndex: 'reviewed_by', key: 'reviewed_by', width: 120, render: (value?: string) => value || '-' },
    {
      title: '操作',
      key: 'action',
      fixed: 'right' as const,
      width: 220,
      render: (_: unknown, record: FormSubmissionItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            详情
          </Button>
          <Button
            size="small"
            icon={<CheckOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'approve')}
          >
            通过
          </Button>
          <Button
            size="small"
            icon={<RollbackOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'return')}
          >
            退回
          </Button>
        </Space>
      ),
    },
  ];

  const pendingReviewColumns = [
    { title: '提交编号', dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: '任务', dataIndex: 'task_name', key: 'task_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.task_name || taskNameById.get(record.task_id) || '-' },
    { title: '提交人', dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: '填报范围', dataIndex: 'folder_id', key: 'folder_id', width: 160, render: folderLabel },
    { title: '所属周期', key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: '提交时间', dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    {
      title: '操作',
      key: 'action',
      fixed: 'right' as const,
      width: 280,
      render: (_: unknown, record: FormSubmissionItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            详情
          </Button>
          <Button size="small" icon={<CheckOutlined />} disabled={!canReviewSubmissionRecord(record)} onClick={() => openReview(record, 'approve')}>
            通过
          </Button>
          <Button size="small" icon={<RollbackOutlined />} disabled={!canReviewSubmissionRecord(record)} onClick={() => openReview(record, 'return')}>
            退回
          </Button>
        </Space>
      ),
    },
  ];

  const todoPanel = (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start', marginBottom: 16, flexWrap: 'wrap' }}>
        <Space direction="vertical" size={2}>
          <Typography.Text strong style={{ fontSize: 16 }}>我的待办</Typography.Text>
          <Typography.Text type="secondary">
            {user?.display_name || user?.username ? `当前账号：${user?.display_name || user?.username}` : '当前账号'}
          </Typography.Text>
        </Space>
        <Space wrap>
          <Button icon={<ReloadOutlined />} onClick={() => fetchData()} loading={loading}>刷新</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreateSubmission} disabled={runningTaskOptions.length === 0}>
            新建提交
          </Button>
        </Space>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12, marginBottom: 16 }}>
        {todoSummaryItems.map(item => (
          <div
            key={item.key}
            role="button"
            tabIndex={0}
            onClick={() => handleTodoSummaryClick(item.key)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                handleTodoSummaryClick(item.key);
              }
            }}
            style={{
              border: '1px solid #e5e7eb',
              borderRadius: 8,
              padding: 12,
              background: item.background,
              minHeight: 78,
              cursor: 'pointer',
            }}
          >
            <Typography.Text type="secondary">{item.label}</Typography.Text>
            <div style={{ marginTop: 8, color: item.color, fontSize: 24, fontWeight: 600, lineHeight: 1.1 }}>
              {item.value}
            </div>
          </div>
        ))}
      </div>

      <Divider titlePlacement="start">任务入口</Divider>
      {todoTaskCards.length ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 12 }}>
          {todoTaskCards.map(item => (
            <div
              key={item.task.id}
              style={{
                border: '1px solid #e5e7eb',
                borderRadius: 8,
                padding: 14,
                background: item.meta.tone,
                minHeight: 190,
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'space-between',
              }}
            >
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'flex-start' }}>
                  <Space direction="vertical" size={2} style={{ minWidth: 0 }}>
                    <Typography.Text strong ellipsis style={{ maxWidth: 240 }}>{item.task.task_name}</Typography.Text>
                    <Typography.Text type="secondary" ellipsis style={{ maxWidth: 240 }}>
                      {item.task.form_name || formNameById.get(item.task.form_id) || '-'}
                    </Typography.Text>
                  </Space>
                  <Tag color={item.meta.color}>{item.meta.label}</Tag>
                </div>
                <Space size={4} wrap style={{ marginTop: 10 }}>
                  {item.task.target_folder_ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}
                </Space>
                <div style={{ marginTop: 12, display: 'grid', gap: 6 }}>
                  <Space size={4} wrap>{renderTaskPeriod(item.task)}</Space>
                  <Typography.Text type="secondary">
                    我的提交：{item.mineCount}
                    {item.latest ? ` / 最近 ${renderTableTime(item.latest.submitted_at || item.latest.updated_at || item.latest.created_at)}` : ''}
                  </Typography.Text>
                  {item.latest ? (
                    <Typography.Text type="secondary" ellipsis>
                      最新记录：{item.latest.submission_code}
                    </Typography.Text>
                  ) : (
                    <Typography.Text type="secondary">最新记录：-</Typography.Text>
                  )}
                </div>
              </div>
              <Space wrap style={{ marginTop: 14 }}>
                <Button
                  type={['need_fill', 'draft', 'returned'].includes(item.statusKey) ? 'primary' : 'default'}
                  onClick={() => handleTodoPrimaryAction(item)}
                >
                  {item.meta.action}
                </Button>
                <Button onClick={() => openTaskDetail(item.task)}>任务详情</Button>
                <Button onClick={() => focusTaskSubmissions(item.task)}>查看提交</Button>
              </Space>
            </div>
          ))}
        </div>
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={getFormFillEmptyText('暂无待办任务')} />
      )}

      <Divider titlePlacement="start">审核待处理</Divider>
      {hasProjectAction('approve') ? (
        <>
          {pendingReviewBackfillCount ? (
            <Alert
              type="warning"
              showIcon
              message={`当前有 ${pendingReviewBackfillCount} 条补填提交待审核`}
              description="补填提交属于历史周期，审核通过或回写前需要确认补填口径。"
              action={(
                <Button size="small" onClick={() => focusSubmissionRecords({ status: 'submitted', period_scope: 'backfill' })}>
                  查看补填待审
                </Button>
              )}
              style={{ marginBottom: 12 }}
            />
          ) : null}
          {renderPeriodLedger(pendingReviewPeriodSummary, {
            title: '审核周期台账',
            description: '待审核提交的周期分布，补填提交会优先提示审核风险。',
            onScope: scope => focusSubmissionRecords({ status: 'submitted', period_scope: scope }),
            onPeriod: periodKey => focusSubmissionRecords({ status: 'submitted', period_key: periodKey }),
          })}
          <Table
            rowKey="id"
            size="small"
            loading={loading}
            dataSource={visiblePendingReviewSubmissions}
            columns={pendingReviewColumns}
            pagination={false}
            locale={createTableLocale('暂无待审核提交')}
            scroll={tableScroll(1080)}
          />
        </>
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={permissionLoading ? '正在校验当前项目/目录权限' : `当前账号在${scopeLabel}暂无审核授权`}
        />
      )}
    </>
  );

  const tabOptions = [
    {
      value: 'todo',
      label: (
        <Space size={6}>
          <span>我的待办</span>
          <Badge count={todoUrgentCount} size="small" overflowCount={99} />
        </Space>
      ),
    },
    {
      value: 'forms',
      label: '填报表单',
    },
    {
      value: 'tasks',
      label: '填报任务',
    },
    {
      value: 'submissions',
      label: '提交记录',
    },
  ];

  const tabContent = {
    todo: todoPanel,
    forms: (
      <Table
        rowKey="id"
        loading={loading}
        dataSource={forms}
        columns={formColumns}
        pagination={false}
        locale={createTableLocale(getFormFillEmptyText('暂无填报表单'))}
        scroll={tableScroll(900)}
      />
    ),
    tasks: (
      <Table
        rowKey="id"
        loading={loading}
        dataSource={tasks}
        columns={taskColumns}
        pagination={false}
        locale={createTableLocale(getFormFillEmptyText('暂无填报任务'))}
        scroll={tableScroll(1500)}
      />
    ),
    submissions: (
      <>
        {submissionFilterBar}
        {submissionPeriodLedger}
        <Table
          rowKey="id"
          loading={loading}
          dataSource={submissions}
          columns={submissionColumns}
          pagination={false}
          locale={createTableLocale(getFormFillEmptyText('暂无提交记录'))}
          scroll={tableScroll(1280)}
        />
      </>
    ),
  };

  return (
    <div>
      <PageHeader
        title="填报管理"
        description={t('pageIntro.formFill')}
        actions={(
          <Space wrap>
            <Button icon={<ReloadOutlined />} onClick={() => fetchData()} loading={loading}>刷新</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateForm} disabled={!hasProjectAction('manage_form')}>新建表单</Button>
            <Button icon={<FileDoneOutlined />} onClick={openCreateTask} disabled={!hasProjectAction('manage_form') || forms.length === 0}>新建任务</Button>
            <Button icon={<PlusOutlined />} onClick={openCreateSubmission} disabled={runningTaskOptions.length === 0}>新建提交</Button>
          </Space>
        )}
      />

      {!permissionLoading && projectId && formScopeActions.length === 0 ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="当前项目/目录暂无填报授权"
          description={formNoPermissionText}
        />
      ) : null}

      <PageToolbar>
        <ProjectScopeSelector
          projectId={projectId}
          folderId={folderId}
          onChange={setProjectScope}
        />
      </PageToolbar>

      <Card styles={{ body: { padding: 16 } }}>
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          <Segmented
            className="form-fill-view-switch"
            options={tabOptions}
            value={activeTab}
            onChange={value => switchTab(value as TabKey)}
          />
          {tabContent[activeTab]}
        </Space>
      </Card>

      <Modal title="新建填报表单" open={formModalOpen} onCancel={() => setFormModalOpen(false)} onOk={handleCreateForm} confirmLoading={saving} destroyOnHidden>
        <Form form={formForm} layout="vertical">
          <Form.Item name="table_config_id" label="关联纳管表" rules={[{ required: true, message: '请选择关联纳管表' }]}>
            <Select showSearch optionFilterProp="label" options={tableOptions} />
          </Form.Item>
          <Form.Item name="folder_id" label="所属目录" rules={[{ required: true, message: '请选择所属目录' }]}>
            <Select options={folderOptions} />
          </Form.Item>
          <Form.Item name="form_name" label="表单名称" rules={[{ required: true, message: '请输入表单名称' }]}>
            <Input />
          </Form.Item>
          <Form.Item name="status" label="状态">
            <Select options={[{ label: '启用', value: 'enabled' }, { label: '草稿', value: 'draft' }]} />
          </Form.Item>
          <Form.Item name="form_type" hidden><Input /></Form.Item>
          <Form.Item name="submit_mode" hidden><Input /></Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title="新建填报任务" open={taskModalOpen} onCancel={() => setTaskModalOpen(false)} onOk={handleCreateTask} confirmLoading={saving} destroyOnHidden>
        <Form form={taskForm} layout="vertical">
          <Form.Item name="form_id" label="填报表单" rules={[{ required: true, message: '请选择填报表单' }]}>
            <Select options={formOptions} />
          </Form.Item>
          <Form.Item name="task_name" label="任务名称" rules={[{ required: true, message: '请输入任务名称' }]}>
            <Input />
          </Form.Item>
          <Form.Item name="target_folder_ids" label="填报范围" rules={[{ required: true, message: '请选择填报范围' }]}>
            <Select mode="multiple" options={folderOptions} />
          </Form.Item>
          <Form.Item name="status" label="状态">
            <Select options={[{ label: '进行中', value: 'running' }, { label: '草稿', value: 'draft' }]} />
          </Form.Item>
          <Form.Item name="cycle_type" label="周期">
            <Select options={TASK_CYCLE_OPTIONS} />
          </Form.Item>
          <Form.Item name="due_at" label="截止时间">
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="submit_policy" hidden><Input /></Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={submissionMode === 'edit' ? '编辑提交' : '新建提交'}
        open={submissionModalOpen}
        onCancel={closeSubmissionModal}
        onOk={() => handleSaveSubmission()}
        confirmLoading={saving}
        destroyOnHidden
        footer={(_, { OkBtn, CancelBtn }) => (
          <Space>
            <CancelBtn />
            {submissionMode === 'create' ? (
              <Button loading={saving} onClick={() => handleSaveSubmission({ continueAdd: true })}>
                保存并继续新增
              </Button>
            ) : null}
            <OkBtn />
          </Space>
        )}
      >
        <Form form={submissionForm} layout="vertical">
          <Form.Item name="task_id" label="填报任务" rules={[{ required: true, message: '请选择填报任务' }]}>
            <Select
              options={submissionMode === 'create' ? runningTaskOptions : taskOptions}
              disabled={submissionMode === 'edit'}
              onChange={(value) => loadSubmissionSchema(value)}
            />
          </Form.Item>
          <Form.Item name="folder_id" label="填报范围" rules={[{ required: true, message: '请选择填报范围' }]}>
            <Select options={submissionFolderOptions} disabled={submissionMode === 'edit'} />
          </Form.Item>
          <FormSchemaRenderer schema={submissionSchema} />
          <Form.Item name="submit" label="提交状态" valuePropName="checked">
            <Switch
              checkedChildren="提交"
              unCheckedChildren="草稿"
              disabled={submissionMode === 'edit'
                ? !editingSubmission || !canSubmitSubmissionRecord(editingSubmission)
                : !canSubmitForTask(submissionTask)}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={reviewAction === 'approve' ? '审核通过' : '退回填报'}
        open={reviewModalOpen}
        onCancel={() => setReviewModalOpen(false)}
        onOk={handleReview}
        confirmLoading={saving}
        destroyOnHidden
        width={900}
      >
        {reviewDetail?.period_review_warning ? (
          <Alert
            type="warning"
            showIcon
            message={reviewDetail.period_review_warning}
            style={{ marginBottom: 12 }}
          />
        ) : null}
        <FormSubmissionPreview
          data={reviewDetail?.data}
          schema={(reviewDetail?.form_schema || null) as FormSchema | null}
          diff={(reviewDetail?.diff || null) as any}
          validation={(reviewDetail?.validation_result || null) as any}
        />
        <Form form={reviewForm} layout="vertical">
          <Form.Item name="comment" label="审核意见">
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="提交详情"
        open={detailModalOpen}
        onCancel={() => setDetailModalOpen(false)}
        footer={null}
        width={900}
        destroyOnHidden
      >
        {detailTarget?.period_review_warning ? (
          <Alert
            type="warning"
            showIcon
            message={detailTarget.period_review_warning}
            style={{ marginBottom: 12 }}
          />
        ) : null}
        <FormSubmissionPreview
          data={detailTarget?.data}
          schema={(detailTarget?.form_schema || null) as FormSchema | null}
          diff={(detailTarget?.diff || null) as any}
          validation={(detailTarget?.validation_result || null) as any}
        />
      </Modal>

      <DetailDrawer
        title={taskDetail?.task_name || '任务详情'}
        subtitle={taskDetail ? `任务编号：${taskDetail.task_code}` : undefined}
        open={taskDrawerOpen}
        onClose={closeTaskDetail}
        width={WIDE_DETAIL_DRAWER_WIDTH}
        actions={taskDetail ? (
          <Space wrap>
            <Button icon={<ReloadOutlined />} loading={taskDetailLoading} onClick={() => loadTaskDetailSubmissions(taskDetail)}>
              刷新
            </Button>
            <Button onClick={() => focusTaskSubmissions(taskDetail)}>查看提交</Button>
            <Button type="primary" disabled={!taskDetailStatusCounts.submitted} onClick={() => focusTaskPendingReview(taskDetail)}>
              待审核
            </Button>
            {renderTaskStatusAction(taskDetail)}
            <Button onClick={closeTaskDetail}>关闭</Button>
          </Space>
        ) : null}
        destroyOnHidden
      >
        {taskDetail ? (
          <>
            <Descriptions
              bordered
              size="small"
              column={2}
              items={[
                { key: 'form', label: '填报表单', children: taskDetail.form_name || '-' },
                { key: 'status', label: '任务状态', children: renderStatus(taskDetail.status) },
                { key: 'folders', label: '填报范围', span: 2, children: <Space size={4} wrap>{taskDetail.target_folder_ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}</Space> },
                { key: 'policy', label: '提交策略', children: taskDetail.submit_policy || '-' },
                { key: 'cycle', label: '周期', children: taskDetail.cycle_type || '-' },
                { key: 'due', label: '截止时间', children: renderTableTime(taskDetail.due_at) },
                { key: 'period', label: '当前周期', children: taskDetail.current_period_label || '-' },
                { key: 'periodDue', label: '本期截止', children: renderTableTime(taskDetail.current_due_at) },
                { key: 'periodPolicy', label: '周期口径', span: 2, children: taskDetail.current_period_policy || '-' },
                { key: 'latest', label: '最近提交', children: renderTableTime(taskDetailLatestSubmissionAt) },
                { key: 'remark', label: '备注', span: 2, children: taskDetail.remark || '-' },
              ]}
            />
            <Divider titlePlacement="start">提交状态</Divider>
            <Space size={6} wrap>
              <Tag color="blue">共 {taskDetailSubmissions.length}</Tag>
              {TASK_STATUS_ORDER.filter(status => taskDetailStatusCounts[status]).map(status => (
                <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
                  {STATUS_LABEL[status] || status} {taskDetailStatusCounts[status]}
                </Tag>
              ))}
              {!taskDetailSubmissions.length ? <Tag>暂无提交</Tag> : null}
            </Space>
            <Divider titlePlacement="start">周期台账</Divider>
            {taskDetailPeriodSummary?.backfill_count ? (
              <Alert
                type="warning"
                showIcon
                message={`该任务存在 ${taskDetailPeriodSummary.backfill_count} 条补填记录`}
                description="补填记录来自历史周期，审核和回写前需要确认补填口径。"
                style={{ marginBottom: 12 }}
              />
            ) : null}
            {renderPeriodLedger(taskDetailPeriodSummary, {
              title: '任务周期台账',
              description: '当前任务范围内的提交周期分布，点击可跳转到提交记录筛选。',
              onScope: scope => focusSubmissionRecords({ task_id: taskDetail.id, period_scope: scope }),
              onPeriod: periodKey => focusSubmissionRecords({ task_id: taskDetail.id, period_key: periodKey }),
            })}
            <Divider titlePlacement="start">任务内提交</Divider>
            <Table
              rowKey="id"
              size="small"
              loading={taskDetailLoading}
              dataSource={taskDetailSubmissions}
              columns={taskDetailSubmissionColumns}
              pagination={false}
              locale={createTableLocale('暂无任务提交记录')}
              scroll={tableScroll(1150)}
            />
          </>
        ) : null}
      </DetailDrawer>
    </div>
  );
}
