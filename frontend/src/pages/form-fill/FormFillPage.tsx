import { useEffect, useMemo, useState, lazy, Suspense } from 'react';
import {
  Alert, Badge, Button, Card, Col, DatePicker, Descriptions, Divider, Empty, Form, Input, Modal, Popconfirm, Radio, Row, Segmented, Select, Space, Spin, Switch, Table, Tabs, Tag, Typography, message,
} from 'antd';
import { CheckOutlined, CloseOutlined, CopyOutlined, EditOutlined, EyeOutlined, FileDoneOutlined, FileSearchOutlined, FileTextOutlined, PauseCircleOutlined, PlayCircleOutlined, PlusOutlined, ReloadOutlined, RollbackOutlined, SendOutlined } from '@ant-design/icons';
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
import { listDatasources, type Datasource } from '../../api/datasource';
import FormColumnEditor, { newColumn, type ColumnDef } from './FormColumnEditor';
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
import type { LedgerColumn, LedgerRow } from './UniverLedgerGrid';

// Heavy Univer engine — lazy so it stays in its own chunk off the main bundle.
const UniverLedgerGrid = lazy(() => import('./UniverLedgerGrid'));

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
  draft: 'formFill.statusDraft',
  enabled: 'formFill.statusEnabled',
  running: 'formFill.statusRunning',
  closed: 'formFill.statusClosed',
  submitted: 'formFill.statusSubmitted',
  returned: 'formFill.statusReturned',
  approved: 'formFill.statusApproved',
  written_back: 'formFill.statusWrittenBack',
  archived: 'formFill.statusArchived',
};

const TASK_STATUS_ORDER = ['draft', 'submitted', 'returned', 'approved', 'written_back'];
const TASK_PERIOD_STATE_META: Record<string, { label: string; color: string }> = {
  open: { label: 'formFill.periodStateOpen', color: 'blue' },
  overdue: { label: 'formFill.periodStateOverdue', color: 'red' },
  closed: { label: 'formFill.periodStateClosed', color: 'default' },
  draft: { label: 'formFill.periodStateDraft', color: 'default' },
};

const TODO_STATUS_META: Record<string, { label: string; color: string; tone: string; action: string; priority: number }> = {
  returned: { label: 'formFill.todoStatusReturned', color: 'orange', tone: '#fff7e6', action: 'formFill.todoActionContinueEdit', priority: 1 },
  draft: { label: 'formFill.todoStatusDraft', color: 'default', tone: '#f8fafc', action: 'formFill.todoActionContinueEdit', priority: 2 },
  need_fill: { label: 'formFill.todoStatusNeedFill', color: 'blue', tone: '#e6f4ff', action: 'formFill.todoActionGoFill', priority: 3 },
  submitted: { label: 'formFill.todoStatusSubmitted', color: 'processing', tone: '#f0f9ff', action: 'formFill.todoActionViewDetail', priority: 4 },
  approved: { label: 'formFill.todoStatusApproved', color: 'green', tone: '#f6ffed', action: 'formFill.todoActionViewDetail', priority: 5 },
  written_back: { label: 'formFill.todoStatusWrittenBack', color: 'purple', tone: '#f9f0ff', action: 'formFill.todoActionViewDetail', priority: 6 },
  closed: { label: 'formFill.todoStatusClosed', color: 'default', tone: '#f5f5f5', action: 'formFill.todoActionViewTask', priority: 7 },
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
  const { t, i18n } = useTranslation();
  const viewerLang = i18n.language === 'en' ? 'en' : 'zh';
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
  // 新建表单·数据落点向导(P-A3): managed=关联纳管表 / collect=平台采集库 / create=指定库建表.
  // collect/create create a physical table (DDL) so they are admin-only.
  const isAdmin = user?.role === 'superadmin' || user?.role === 'admin';
  const [storageMode, setStorageMode] = useState<'managed' | 'collect' | 'create'>('managed');
  const [collectColumns, setCollectColumns] = useState<ColumnDef[]>([]);
  const [createDatasources, setCreateDatasources] = useState<Datasource[]>([]);
  const [createDsId, setCreateDsId] = useState<number | undefined>();
  const [taskModalOpen, setTaskModalOpen] = useState(false);
  const [submissionModalOpen, setSubmissionModalOpen] = useState(false);
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [detailModalOpen, setDetailModalOpen] = useState(false);
  const [reviewAction, setReviewAction] = useState<'approve' | 'return'>('approve');
  const [reviewTarget, setReviewTarget] = useState<FormSubmissionItem | null>(null);
  const [reviewDetail, setReviewDetail] = useState<FormSubmissionItem | null>(null);
  const [detailTarget, setDetailTarget] = useState<FormSubmissionItem | null>(null);
  // Record viewer: WPS-style in-page tabs, one per form, each a read-only multi-row
  // Excel grid of that form's records (replaces the per-record detail popup).
  const [viewerForms, setViewerForms] = useState<{ formId: number; formName: string }[]>([]);
  const [viewerActive, setViewerActive] = useState<string | undefined>();
  const [viewerData, setViewerData] = useState<Record<number, { columns: LedgerColumn[]; rows: LedgerRow[]; loading: boolean }>>({});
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
  const submissionStatusOptions = useMemo(() => ['draft', 'submitted', 'returned', 'approved', 'written_back'].map(status => ({
    label: t(STATUS_LABEL[status] || status),
    value: status,
  })), [t]);
  const taskCycleOptions = useMemo(() => [
    { label: t('formFill.cycleOnce'), value: 'once' },
    { label: t('formFill.cycleDaily'), value: 'daily' },
    { label: t('formFill.cycleWeekly'), value: 'weekly' },
    { label: t('formFill.cycleMonthly'), value: 'monthly' },
  ], [t]);
  const periodScopeOptions = useMemo(() => [
    { label: t('formFill.periodScopeAll'), value: 'all' },
    { label: t('formFill.periodScopeCurrent'), value: 'current' },
    { label: t('formFill.periodScopeBackfill'), value: 'backfill' },
  ], [t]);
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
  const formNoPermissionText = t('formFill.noPermissionText', { scope: scopeLabel });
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
    <Tag color={STATUS_COLOR[status] || 'default'}>{STATUS_LABEL[status] ? t(STATUS_LABEL[status]) : status}</Tag>
  );

  const renderTaskPeriod = (record: FormTaskItem) => {
    const meta = TASK_PERIOD_STATE_META[record.current_period_state || 'open'] || TASK_PERIOD_STATE_META.open;
    return (
      <Space size={4} wrap>
        <Tag color={record.current_period_overdue ? 'red' : 'blue'}>{record.current_period_label || record.cycle_type || '-'}</Tag>
        <Tag color={meta.color}>{t(meta.label)}</Tag>
        {record.current_due_at ? <Typography.Text type="secondary">{renderTableTime(record.current_due_at)}</Typography.Text> : null}
      </Space>
    );
  };

  const renderSubmissionPeriod = (record: FormSubmissionItem) => (
    <Space size={4} wrap>
      <Tag color={record.is_current_period_submission === false ? 'orange' : 'blue'}>
        {record.submission_period_label || '-'}
      </Tag>
      {record.is_current_period_submission === false ? <Tag color="orange">{t('formFill.backfill')}</Tag> : null}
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
          action: 'formFill.todoActionViewTask',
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
      { key: 'todo', label: t('formFill.summaryTodo'), value: todoUrgentCount, color: '#1677ff', background: '#e6f4ff' },
      { key: 'submitted', label: t('formFill.summaryMyPendingReview'), value: todoSubmittedCount, color: '#08979c', background: '#e6fffb' },
      { key: 'review', label: t('formFill.summaryReviewByMe'), value: visiblePendingReviewSubmissions.length, color: '#d46b08', background: '#fff7e6' },
      { key: 'done', label: t('formFill.summaryApprovedWritten'), value: todoCompletedCount, color: '#389e0d', background: '#f6ffed' },
    ];
    if (hasProjectAction('approve')) {
      items.splice(3, 0, {
        key: 'reviewBackfill',
        label: t('formFill.summaryBackfillPending'),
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
    t,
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
      message.error(errorMessage(err, t('formFill.loadDataFailed')));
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
      message.error(errorMessage(err, t('formFill.loadTaskSubmissionsFailed')));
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
    setStorageMode('managed');
    setCollectColumns([newColumn()]);
    setCreateDsId(undefined);
    formForm.setFieldsValue({
      folder_id: folderId,
      status: 'enabled',
      submit_mode: 'review_writeback',
      form_type: 'single_table',
    });
    setFormModalOpen(true);
    if (isAdmin) {
      listDatasources({ page_size: 100, project_id: projectId }).then(r => {
        setCreateDatasources(Array.isArray(r.data) ? r.data : []);
      }).catch(() => setCreateDatasources([]));
    }
  };

  const handleCreateForm = async () => {
    if (!projectId) return;
    try {
      const values = await formForm.validateFields();
      const base = {
        project_id: projectId,
        folder_id: values.folder_id,
        form_name: values.form_name,
        form_type: values.form_type,
        status: values.status,
        submit_mode: values.submit_mode,
        remark: values.remark,
      };
      let payload;
      if (storageMode === 'managed') {
        payload = { ...base, storage_mode: 'managed' as const, table_config_id: values.table_config_id };
      } else {
        const fields = collectColumns
          .filter(c => (c.label || '').trim() || (c.name || '').trim())
          .map((c, i) => ({
            name: (c.name || '').trim() || `f${i + 1}`,
            type: c.type,
            required: c.required,
            label: (c.label || '').trim() || undefined,
          }));
        if (fields.length === 0) { message.warning(t('formColEditor.needColumns')); return; }
        if (storageMode === 'create' && !createDsId) { message.warning(t('formFill.selectCreateDatasource')); return; }
        payload = {
          ...base,
          storage_mode: storageMode,
          collection: {
            datasource_id: storageMode === 'create' ? createDsId : undefined,
            table_name: values.collect_table_name || undefined,
            table_alias: values.form_name,
            fields,
          },
        };
      }
      setSaving(true);
      await createProjectForm(payload);
      message.success(t('formFill.formCreated'));
      setFormModalOpen(false);
      formForm.resetFields();
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.createFormFailed')));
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
      message.success(t('formFill.taskCreated'));
      setTaskModalOpen(false);
      taskForm.resetFields();
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.createTaskFailed')));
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
      message.error(errorMessage(err, t('formFill.loadFormSchemaFailed')));
    }
  };

  // The fill entry is an inline panel at the top (not a modal) — scroll it into
  // view when it opens so a click from a scrolled-down list isn't a silent no-op.
  useEffect(() => {
    if (submissionModalOpen) window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [submissionModalOpen]);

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
      message.warning(t('formFill.noFillableRunningTask'));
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
      message.warning(t('formFill.noPermissionAddSubmission'));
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
      message.warning(t('formFill.taskNotRunningCannotEdit'));
      return;
    }
    try {
      setSaving(true);
      const res = await getFormSubmission(record.id);
      const detail = res.data;
      const task = tasks.find(item => item.id === detail.task_id) || null;
      if (!task) {
        message.error(t('formFill.taskNotVisibleCannotEdit'));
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
      message.error(errorMessage(err, t('formFill.loadSubmissionFailed')));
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
          message.warning(t('formFill.noPermissionEditSubmission'));
          return;
        }
        if (values.submit && !canSubmitSubmissionRecord(editingSubmission)) {
          message.warning(t('formFill.noPermissionSubmitRecord'));
          return;
        }
      } else {
        if (!canCreateSubmissionForTask(selectedTask)) {
          message.warning(t('formFill.noFillableRunningTask'));
          return;
        }
        if (values.submit && !canSubmitForTask(selectedTask)) {
          message.warning(t('formFill.noPermissionDirectSubmit'));
          return;
        }
        if (!values.submit && !canSaveDraftForTask(selectedTask)) {
          message.warning(t('formFill.noPermissionSaveDraft'));
          return;
        }
      }
      setSaving(true);
      if (submissionMode === 'edit' && editingSubmission) {
        await updateFormSubmission(editingSubmission.id, { data });
        if (values.submit) {
          await submitFormSubmission(editingSubmission.id);
          message.success(t('formFill.dataResubmitted'));
        } else {
          message.success(t('formFill.dataUpdatedToDraft'));
        }
      } else {
        await createFormSubmission(values.task_id, {
          folder_id: values.folder_id,
          data,
          submit: values.submit,
        });
        message.success(values.submit ? t('formFill.dataSubmitted') : t('formFill.draftSaved'));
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
      message.error(errorMessage(err, t('formFill.saveDataFailed')));
    } finally {
      setSaving(false);
    }
  };

  const openReview = async (record: FormSubmissionItem, action: 'approve' | 'return') => {
    if (!canReviewSubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionReview'));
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
      message.error(errorMessage(err, t('formFill.loadDetailFailed')));
    }
  };

  // Open (or focus) a per-form viewer tab and load that form's records as a
  // read-only multi-row grid. Replaces the per-record detail popup.
  const openDetail = async (record: FormSubmissionItem) => {
    const formId = record.form_id;
    const formName = record.form_name || `#${formId}`;
    setViewerForms(prev => (prev.some(f => f.formId === formId) ? prev : [...prev, { formId, formName }]));
    setViewerActive(String(formId));
    window.scrollTo({ top: 0, behavior: 'smooth' });
    setViewerData(prev => ({ ...prev, [formId]: { columns: [], rows: [], loading: true } }));
    try {
      const res = await listFormSubmissions({ project_id: projectId, folder_id: folderId, include_data: true });
      const records = (res.data.items || []).filter((s: FormSubmissionItem) => s.form_id === formId);
      const schemaFields = ((records.find(r => r.form_schema)?.form_schema as { fields?: any[] } | undefined)?.fields) || [];
      const columns: LedgerColumn[] = schemaFields.map((f: any) => ({ field_name: f.field_name, field_alias: f.field_alias, required: f.required }));
      const rows: LedgerRow[] = records.map(s => {
        const row: LedgerRow = { _key: String(s.id) };
        columns.forEach(c => { const v = (s.data || {})[c.field_name]; row[c.field_name] = v == null ? '' : v; });
        return row;
      });
      setViewerData(prev => ({ ...prev, [formId]: { columns, rows, loading: false } }));
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.loadDetailFailed')));
      setViewerData(prev => ({ ...prev, [formId]: { columns: [], rows: [], loading: false } }));
    }
  };

  const closeViewerForm = (formId: number) => {
    setViewerForms(prev => prev.filter(f => f.formId !== formId));
    setViewerData(prev => { const next = { ...prev }; delete next[formId]; return next; });
    setViewerActive(prev => {
      if (prev !== String(formId)) return prev;
      const remaining = viewerForms.filter(f => f.formId !== formId);
      return remaining.length ? String(remaining[remaining.length - 1].formId) : undefined;
    });
  };

  const handleWritebackPreview = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionWriteback'));
      return;
    }
    try {
      setSaving(true);
      const res = await generateSubmissionWritebackPreview(record.id);
      message.success(t('formFill.writebackPreviewGenerated'));
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.generateWritebackPreviewFailed')));
    } finally {
      setSaving(false);
    }
  };

  const handlePrepareBackup = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionPrepareBackup'));
      return;
    }
    try {
      setSaving(true);
      const res = await prepareSubmissionWritebackBackup(record.id);
      message.success(t('formFill.backupGenerated'));
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.generateBackupFailed')));
    } finally {
      setSaving(false);
    }
  };

  const handleExecuteWriteback = async (record: FormSubmissionItem) => {
    if (!canWritebackSubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionExecuteWriteback'));
      return;
    }
    try {
      setSaving(true);
      const res = await executeSubmissionWriteback(record.id);
      message.success(t('formFill.writebackExecuted'));
      setDetailTarget(res.data);
      setDetailModalOpen(true);
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.executeWritebackFailed')));
    } finally {
      setSaving(false);
    }
  };

  const handleSubmitExisting = async (record: FormSubmissionItem) => {
    if (!canSubmitSubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionSubmitRecord'));
      return;
    }
    if (!isTaskRunning(record.task_id)) {
      message.warning(t('formFill.taskNotRunningCannotSubmit'));
      return;
    }
    try {
      setSaving(true);
      await submitFormSubmission(record.id);
      message.success(t('formFill.dataSubmitted'));
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.submitDataFailed')));
    } finally {
      setSaving(false);
    }
  };

  const handleCopySubmission = async (record: FormSubmissionItem) => {
    if (!canCopySubmissionRecord(record)) {
      message.warning(t('formFill.noPermissionCopy'));
      return;
    }
    if (!isTaskRunning(record.task_id)) {
      message.warning(t('formFill.taskNotRunningCannotCopy'));
      return;
    }
    try {
      setSaving(true);
      const res = await copyFormSubmissionAsDraft(record.id);
      message.success(t('formFill.copiedAsDraft', { code: res.data.submission_code }));
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.copyDraftFailed')));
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
      message.success(reviewAction === 'approve' ? t('formFill.reviewApproved') : t('formFill.reviewReturned'));
      setReviewModalOpen(false);
      setReviewTarget(null);
      setReviewDetail(null);
      await fetchData();
      if (taskDetail) {
        await loadTaskDetailSubmissions(taskDetail);
      }
    } catch (err: any) {
      message.error(errorMessage(err, t('formFill.reviewFailed')));
    } finally {
      setSaving(false);
    }
  };

  const handleUpdateTaskStatus = async (record: FormTaskItem, status: 'running' | 'closed') => {
    try {
      setSaving(true);
      const res = await updateFormTaskStatus(record.id, { status });
      message.success(status === 'closed' ? t('formFill.taskClosed') : t('formFill.taskReopened'));
      if (taskDetail?.id === record.id) {
        setTaskDetail(res.data);
        await loadTaskDetailSubmissions(res.data);
      }
      fetchData();
    } catch (err: any) {
      message.error(errorMessage(err, status === 'closed' ? t('formFill.closeTaskFailed') : t('formFill.reopenTaskFailed')));
    } finally {
      setSaving(false);
    }
  };

  const renderTaskStatusAction = (record: FormTaskItem) => {
    if (record.status === 'closed') {
      return (
        <Popconfirm
          title={t('formFill.reopenTaskTitle')}
          description={t('formFill.reopenTaskDesc')}
          okText={t('formFill.reopen')}
          cancelText={t('formFill.cancel')}
          disabled={!canManageTask(record)}
          onConfirm={() => handleUpdateTaskStatus(record, 'running')}
        >
          <Button
            size="small"
            icon={<PlayCircleOutlined />}
            disabled={!canManageTask(record)}
            loading={saving}
          >
            {t('formFill.reopen')}
          </Button>
        </Popconfirm>
      );
    }
    return (
      <Popconfirm
        title={t('formFill.closeTaskTitle')}
        description={t('formFill.closeTaskDesc')}
        okText={t('formFill.close')}
        cancelText={t('formFill.cancel')}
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
          {t('formFill.close')}
        </Button>
      </Popconfirm>
    );
  };

  const formColumns = [
    { title: t('formFill.colFormName'), dataIndex: 'form_name', key: 'form_name', width: 180 },
    { title: t('formFill.colRelatedTable'), dataIndex: 'table_alias', key: 'table_alias', width: 180, render: (_: unknown, record: ProjectFormItem) => record.table_alias || record.table_name },
    { title: t('formFill.colFolder'), dataIndex: 'folder_id', key: 'folder_id', width: 180, render: folderLabel },
    { title: t('formFill.colStatus'), dataIndex: 'status', key: 'status', width: 100, render: renderStatus },
    { title: t('formFill.colUpdatedAt'), dataIndex: 'updated_at', key: 'updated_at', width: 170, render: renderTableTime },
  ];

  const taskColumns = [
    { title: t('formFill.colTaskName'), dataIndex: 'task_name', key: 'task_name', width: 180 },
    { title: t('formFill.colForm'), dataIndex: 'form_name', key: 'form_name', width: 160 },
    { title: t('formFill.colFillScope'), dataIndex: 'target_folder_ids', key: 'target_folder_ids', width: 240, render: (ids: number[]) => <Space size={4} wrap>{ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}</Space> },
    {
      title: t('formFill.colCurrentPeriod'),
      key: 'current_period',
      width: 220,
      render: (_: unknown, record: FormTaskItem) => renderTaskPeriod(record),
    },
    {
      title: t('formFill.colSubmissionCount'),
      dataIndex: 'submission_total',
      key: 'submission_total',
      width: 220,
      render: (_: unknown, record: FormTaskItem) => {
        const counts = record.submission_status_counts || {};
        const total = record.submission_total || 0;
        if (!total) return <Tag>0</Tag>;
        return (
          <Space size={4} wrap>
            <Tag color="blue">{t('formFill.totalCount', { count: total })}</Tag>
            {TASK_STATUS_ORDER.filter(status => counts[status]).map(status => (
              <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
                {STATUS_LABEL[status] ? t(STATUS_LABEL[status]) : status} {counts[status]}
              </Tag>
            ))}
          </Space>
        );
      },
    },
    { title: t('formFill.colStatus'), dataIndex: 'status', key: 'status', width: 100, render: renderStatus },
    { title: t('formFill.colUpdatedAt'), dataIndex: 'updated_at', key: 'updated_at', width: 170, render: renderTableTime },
    {
      title: t('formFill.colAction'),
      key: 'action',
      fixed: 'right' as const,
      width: 320,
      render: (_: unknown, record: FormTaskItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openTaskDetail(record)}>
            {t('formFill.detail')}
          </Button>
          <Button size="small" onClick={() => focusTaskSubmissions(record)}>
            {t('formFill.viewSubmissions')}
          </Button>
          {renderTaskStatusAction(record)}
        </Space>
      ),
    },
  ];

  const submissionColumns = [
    { title: t('formFill.colSubmissionCode'), dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: t('formFill.colTask'), dataIndex: 'task_name', key: 'task_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.task_name || taskNameById.get(record.task_id) || '-' },
    { title: t('formFill.colForm'), dataIndex: 'form_name', key: 'form_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.form_name || formNameById.get(record.form_id) || '-' },
    { title: t('formFill.colSubmitter'), dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: t('formFill.colFillScope'), dataIndex: 'folder_id', key: 'folder_id', width: 180, render: folderLabel },
    { title: t('formFill.colPeriod'), key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: t('formFill.colStatus'), dataIndex: 'status', key: 'status', width: 110, render: renderStatus },
    { title: t('formFill.colSubmittedAt'), dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    { title: t('formFill.colReviewer'), dataIndex: 'reviewed_by', key: 'reviewed_by', width: 120, render: (value?: string) => value || '-' },
    {
      title: t('formFill.colAction'),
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
            {t('formFill.detail')}
          </Button>
          <Button
            size="small"
            icon={<EditOutlined />}
            disabled={!canEditSubmission(record)}
            loading={saving}
            onClick={() => openEditSubmission(record)}
          >
            {t('formFill.edit')}
          </Button>
          <Button
            size="small"
            icon={<CopyOutlined />}
            disabled={!canCopySubmissionRecord(record)}
            loading={saving}
            onClick={() => handleCopySubmission(record)}
          >
            {t('formFill.copy')}
          </Button>
          <Popconfirm
            title={t('formFill.submitDataTitle')}
            description={t('formFill.submitDataDesc')}
            okText={t('formFill.submit')}
            cancelText={t('formFill.cancel')}
            disabled={!canSubmitSubmissionRecord(record)}
            onConfirm={() => handleSubmitExisting(record)}
          >
            <Button
              size="small"
              icon={<SendOutlined />}
              disabled={!canSubmitSubmissionRecord(record)}
              loading={saving}
            >
              {t('formFill.submit')}
            </Button>
          </Popconfirm>
          <Button
            size="small"
            icon={<FileSearchOutlined />}
            disabled={!canWritebackSubmissionRecord(record)}
            loading={saving}
            onClick={() => handleWritebackPreview(record)}
          >
            {t('formFill.preview')}
          </Button>
          <Popconfirm
            title={t('formFill.prepareBackupTitle')}
            description={t('formFill.prepareBackupDesc')}
            okText={t('formFill.generate')}
            cancelText={t('formFill.cancel')}
            disabled={!canWritebackSubmissionRecord(record)}
            onConfirm={() => handlePrepareBackup(record)}
          >
            <Button
              size="small"
              icon={<FileDoneOutlined />}
              disabled={!canWritebackSubmissionRecord(record)}
              loading={saving}
            >
              {t('formFill.backup')}
            </Button>
          </Popconfirm>
          <Popconfirm
            title={t('formFill.executeWritebackTitle')}
            description={t('formFill.executeWritebackDesc')}
            okText={t('formFill.execute')}
            cancelText={t('formFill.cancel')}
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
              {t('formFill.writeback')}
            </Button>
          </Popconfirm>
          <Button
            size="small"
            icon={<FileTextOutlined />}
            disabled={!record.writeback_batch_no}
            onClick={() => openWritebackLog(record)}
          >
            {t('formFill.log')}
          </Button>
          <Button
            size="small"
            icon={<CheckOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'approve')}
          >
            {t('formFill.approve')}
          </Button>
          <Button
            size="small"
            icon={<RollbackOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'return')}
          >
            {t('formFill.return')}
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
        placeholder={t('formFill.colTask')}
        style={{ width: 180 }}
        value={submissionFilters.task_id}
        options={taskOptions}
        onChange={(value) => applySubmissionFilters({ task_id: value })}
      />
      <Select
        allowClear
        placeholder={t('formFill.colStatus')}
        style={{ width: 140 }}
        value={submissionFilters.status}
        options={submissionStatusOptions}
        onChange={(value) => applySubmissionFilters({ status: value })}
      />
      {submissionFilters.statuses?.length ? (
        <Space size={4} wrap>
          {submissionFilters.statuses.map(status => (
            <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
              {STATUS_LABEL[status] ? t(STATUS_LABEL[status]) : status}
            </Tag>
          ))}
          <Button size="small" onClick={() => applySubmissionFilters({ statuses: undefined })}>
            {t('formFill.clearStatusGroup')}
          </Button>
        </Space>
      ) : null}
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder={t('formFill.colFillScope')}
        style={{ width: 180 }}
        value={submissionFilters.folder_id}
        options={submissionFilterFolderOptions}
        disabled={!!folderId}
        onChange={(value) => applySubmissionFilters({ folder_id: value })}
      />
      <Select
        placeholder={t('formFill.periodScope')}
        style={{ width: 140 }}
        value={submissionFilters.period_scope || 'all'}
        options={periodScopeOptions}
        onChange={(value) => applySubmissionFilters({
          period_scope: value === 'all' ? undefined : value as SubmissionFilters['period_scope'],
        })}
      />
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder={t('formFill.colPeriod')}
        style={{ width: 180 }}
        value={submissionFilters.period_key}
        options={submissionPeriodOptions}
        onChange={(value) => applySubmissionFilters({ period_key: value })}
      />
      <Input
        allowClear
        placeholder={t('formFill.colSubmitter')}
        style={{ width: 160 }}
        value={submissionFilters.submitter_user}
        onChange={(event) => applySubmissionFilters({ submitter_user: event.target.value || undefined })}
      />
      <Space size={6}>
        <span>{t('formFill.myFilling')}</span>
        <Switch
          checked={!!submissionFilters.mine}
          onChange={(checked) => applySubmissionFilters({ mine: checked })}
        />
      </Space>
      <Button onClick={focusPendingReview}>{t('formFill.pendingReview')}</Button>
      <Button onClick={resetSubmissionFilters}>{t('formFill.reset')}</Button>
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
              <Typography.Text strong>{options?.title || t('formFill.periodLedger')}</Typography.Text>
              <Typography.Text type="secondary">
                {options?.description || t('formFill.periodLedgerDesc')}
              </Typography.Text>
            </Space>
            <Space wrap>
              <Button size="small" onClick={() => onScope(undefined)}>
                {t('formFill.scopeAll', { count: summary.total || 0 })}
              </Button>
              <Button size="small" onClick={() => onScope('current')}>
                {t('formFill.scopeCurrent', { count: summary.current_period_count || 0 })}
              </Button>
              <Button size="small" danger onClick={() => onScope('backfill')}>
                {t('formFill.scopeBackfill', { count: summary.backfill_count || 0 })}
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
                {item.backfill_count ? t('formFill.periodTagBackfill', { count: item.backfill_count }) : ''}
              </Tag>
            ))}
            {summary.periods?.length ? null : <Tag>{t('formFill.noPeriodRecord')}</Tag>}
            {summary.latest_activity_at ? (
              <Typography.Text type="secondary">
                {t('formFill.latestSubmission')}{renderTableTime(summary.latest_activity_at)}
              </Typography.Text>
            ) : null}
          </Space>
        </Space>
      </div>
    );
  };

  const submissionPeriodLedger = renderPeriodLedger(submissionPeriodSummary);

  const taskDetailSubmissionColumns = [
    { title: t('formFill.colSubmissionCode'), dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: t('formFill.colSubmitter'), dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: t('formFill.colFillScope'), dataIndex: 'folder_id', key: 'folder_id', width: 160, render: folderLabel },
    { title: t('formFill.colPeriod'), key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: t('formFill.colStatus'), dataIndex: 'status', key: 'status', width: 110, render: renderStatus },
    { title: t('formFill.colSubmittedAt'), dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    { title: t('formFill.colReviewer'), dataIndex: 'reviewed_by', key: 'reviewed_by', width: 120, render: (value?: string) => value || '-' },
    {
      title: t('formFill.colAction'),
      key: 'action',
      fixed: 'right' as const,
      width: 220,
      render: (_: unknown, record: FormSubmissionItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            {t('formFill.detail')}
          </Button>
          <Button
            size="small"
            icon={<CheckOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'approve')}
          >
            {t('formFill.approve')}
          </Button>
          <Button
            size="small"
            icon={<RollbackOutlined />}
            disabled={!canReviewSubmissionRecord(record)}
            onClick={() => openReview(record, 'return')}
          >
            {t('formFill.return')}
          </Button>
        </Space>
      ),
    },
  ];

  const pendingReviewColumns = [
    { title: t('formFill.colSubmissionCode'), dataIndex: 'submission_code', key: 'submission_code', width: 190 },
    { title: t('formFill.colTask'), dataIndex: 'task_name', key: 'task_name', width: 160, render: (_: unknown, record: FormSubmissionItem) => record.task_name || taskNameById.get(record.task_id) || '-' },
    { title: t('formFill.colSubmitter'), dataIndex: 'submitter_user', key: 'submitter_user', width: 120 },
    { title: t('formFill.colFillScope'), dataIndex: 'folder_id', key: 'folder_id', width: 160, render: folderLabel },
    { title: t('formFill.colPeriod'), key: 'period', width: 170, render: (_: unknown, record: FormSubmissionItem) => renderSubmissionPeriod(record) },
    { title: t('formFill.colSubmittedAt'), dataIndex: 'submitted_at', key: 'submitted_at', width: 170, render: renderTableTime },
    {
      title: t('formFill.colAction'),
      key: 'action',
      fixed: 'right' as const,
      width: 280,
      render: (_: unknown, record: FormSubmissionItem) => (
        <Space size={4} wrap>
          <Button size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            {t('formFill.detail')}
          </Button>
          <Button size="small" icon={<CheckOutlined />} disabled={!canReviewSubmissionRecord(record)} onClick={() => openReview(record, 'approve')}>
            {t('formFill.approve')}
          </Button>
          <Button size="small" icon={<RollbackOutlined />} disabled={!canReviewSubmissionRecord(record)} onClick={() => openReview(record, 'return')}>
            {t('formFill.return')}
          </Button>
        </Space>
      ),
    },
  ];

  const todoPanel = (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start', marginBottom: 16, flexWrap: 'wrap' }}>
        <Space direction="vertical" size={2}>
          <Typography.Text strong style={{ fontSize: 16 }}>{t('formFill.myTodo')}</Typography.Text>
          <Typography.Text type="secondary">
            {user?.display_name || user?.username ? t('formFill.currentAccountWithName', { name: user?.display_name || user?.username }) : t('formFill.currentAccount')}
          </Typography.Text>
        </Space>
        <Space wrap>
          <Button icon={<ReloadOutlined />} onClick={() => fetchData()} loading={loading}>{t('formFill.refresh')}</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreateSubmission} disabled={runningTaskOptions.length === 0}>
            {t('formFill.newSubmission')}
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

      <Divider titlePlacement="start">{t('formFill.taskEntry')}</Divider>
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
                  <Tag color={item.meta.color}>{t(item.meta.label)}</Tag>
                </div>
                <Space size={4} wrap style={{ marginTop: 10 }}>
                  {item.task.target_folder_ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}
                </Space>
                <div style={{ marginTop: 12, display: 'grid', gap: 6 }}>
                  <Space size={4} wrap>{renderTaskPeriod(item.task)}</Space>
                  <Typography.Text type="secondary">
                    {t('formFill.myCardSubmission')}{item.mineCount}
                    {item.latest ? t('formFill.cardLatestTime', { time: renderTableTime(item.latest.submitted_at || item.latest.updated_at || item.latest.created_at) }) : ''}
                  </Typography.Text>
                  {item.latest ? (
                    <Typography.Text type="secondary" ellipsis>
                      {t('formFill.latestRecord')}{item.latest.submission_code}
                    </Typography.Text>
                  ) : (
                    <Typography.Text type="secondary">{t('formFill.latestRecord')}-</Typography.Text>
                  )}
                </div>
              </div>
              <Space wrap style={{ marginTop: 14 }}>
                <Button
                  type={['need_fill', 'draft', 'returned'].includes(item.statusKey) ? 'primary' : 'default'}
                  onClick={() => handleTodoPrimaryAction(item)}
                >
                  {t(item.meta.action)}
                </Button>
                <Button onClick={() => openTaskDetail(item.task)}>{t('formFill.taskDetail')}</Button>
                <Button onClick={() => focusTaskSubmissions(item.task)}>{t('formFill.viewSubmissions')}</Button>
              </Space>
            </div>
          ))}
        </div>
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={getFormFillEmptyText(t('formFill.emptyTodoTask'))} />
      )}

      <Divider titlePlacement="start">{t('formFill.reviewPending')}</Divider>
      {hasProjectAction('approve') ? (
        <>
          {pendingReviewBackfillCount ? (
            <Alert
              type="warning"
              showIcon
              message={t('formFill.backfillPendingAlert', { count: pendingReviewBackfillCount })}
              description={t('formFill.backfillPendingAlertDesc')}
              action={(
                <Button size="small" onClick={() => focusSubmissionRecords({ status: 'submitted', period_scope: 'backfill' })}>
                  {t('formFill.viewBackfillPending')}
                </Button>
              )}
              style={{ marginBottom: 12 }}
            />
          ) : null}
          {renderPeriodLedger(pendingReviewPeriodSummary, {
            title: t('formFill.reviewPeriodLedger'),
            description: t('formFill.reviewPeriodLedgerDesc'),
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
            locale={createTableLocale(t('formFill.emptyPendingReview'))}
            scroll={tableScroll(1080)}
          />
        </>
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={permissionLoading ? t('formFill.checkingPermission') : t('formFill.noReviewPermission', { scope: scopeLabel })}
        />
      )}
    </>
  );

  const tabOptions = [
    {
      value: 'todo',
      label: (
        <Space size={6}>
          <span>{t('formFill.myTodo')}</span>
          <Badge count={todoUrgentCount} size="small" overflowCount={99} />
        </Space>
      ),
    },
    {
      value: 'forms',
      label: t('formFill.tabForms'),
    },
    {
      value: 'tasks',
      label: t('formFill.tabTasks'),
    },
    {
      value: 'submissions',
      label: t('formFill.tabSubmissions'),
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
        locale={createTableLocale(getFormFillEmptyText(t('formFill.emptyForms')))}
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
        locale={createTableLocale(getFormFillEmptyText(t('formFill.emptyTasks')))}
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
          locale={createTableLocale(getFormFillEmptyText(t('formFill.emptySubmissions')))}
          scroll={tableScroll(1280)}
        />
      </>
    ),
  };

  return (
    <div>
      <PageHeader
        title={t('formFill.pageTitle')}
        description={t('pageIntro.formFill')}
        actions={(
          <Space wrap>
            <Button icon={<ReloadOutlined />} onClick={() => fetchData()} loading={loading}>{t('formFill.refresh')}</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateForm} disabled={!hasProjectAction('manage_form')}>{t('formFill.newForm')}</Button>
            <Button icon={<FileDoneOutlined />} onClick={openCreateTask} disabled={!hasProjectAction('manage_form') || forms.length === 0}>{t('formFill.newTask')}</Button>
            <Button icon={<PlusOutlined />} onClick={openCreateSubmission} disabled={runningTaskOptions.length === 0}>{t('formFill.newSubmission')}</Button>
          </Space>
        )}
      />

      {!permissionLoading && projectId && formScopeActions.length === 0 ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message={t('formFill.noScopePermissionTitle')}
          description={formNoPermissionText}
        />
      ) : null}

      {/* Has scope permission but nothing fillable yet — guide each role to the
          next step instead of leaving disabled buttons that read as "broken". */}
      {!permissionLoading && projectId && formScopeActions.length > 0 && runningTaskOptions.length === 0 ? (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message={t('formFill.onboardTitle')}
          description={
            hasProjectAction('manage_form')
              ? (forms.length === 0 ? t('formFill.onboardNoForm') : t('formFill.onboardNoTask'))
              : t('formFill.onboardFillerNoTask')
          }
        />
      ) : null}

      <PageToolbar>
        <ProjectScopeSelector
          projectId={projectId}
          folderId={folderId}
          onChange={setProjectScope}
        />
      </PageToolbar>

      {/* Single-row fill entry — inline panel (no modal), filler-facing form. */}
      {submissionModalOpen && (
        <Card
          size="small"
          style={{ marginBottom: 12 }}
          title={submissionMode === 'edit' ? t('formFill.editSubmissionTitle') : t('formFill.newSubmissionTitle')}
          extra={<Button type="text" icon={<CloseOutlined />} onClick={closeSubmissionModal} />}
        >
          <Form form={submissionForm} layout="vertical">
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="task_id" label={t('formFill.fillTask')} rules={[{ required: true, message: t('formFill.selectFillTask') }]}>
                  <Select
                    options={submissionMode === 'create' ? runningTaskOptions : taskOptions}
                    disabled={submissionMode === 'edit'}
                    onChange={(value) => loadSubmissionSchema(value)}
                  />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="folder_id" label={t('formFill.colFillScope')} rules={[{ required: true, message: t('formFill.selectFillScope') }]}>
                  <Select options={submissionFolderOptions} disabled={submissionMode === 'edit'} />
                </Form.Item>
              </Col>
            </Row>
            <FormSchemaRenderer schema={submissionSchema} />
            <Form.Item name="submit" label={t('formFill.submitStatus')} valuePropName="checked">
              <Switch
                checkedChildren={t('formFill.submit')}
                unCheckedChildren={t('formFill.statusDraft')}
                disabled={submissionMode === 'edit'
                  ? !editingSubmission || !canSubmitSubmissionRecord(editingSubmission)
                  : !canSubmitForTask(submissionTask)}
              />
            </Form.Item>
          </Form>
          <Space>
            <Button onClick={closeSubmissionModal}>{t('formFill.cancel')}</Button>
            {submissionMode === 'create' ? (
              <Button loading={saving} onClick={() => handleSaveSubmission({ continueAdd: true })}>
                {t('formFill.saveAndContinue')}
              </Button>
            ) : null}
            <Button type="primary" loading={saving} onClick={() => handleSaveSubmission()}>{t('formFill.save')}</Button>
          </Space>
        </Card>
      )}

      {/* Record viewer — WPS-style tabs, one per form, read-only multi-row grid. */}
      {viewerForms.length > 0 && (
        <Card size="small" style={{ marginBottom: 12 }} styles={{ body: { padding: 0 } }}>
          <Tabs
            type="editable-card"
            hideAdd
            activeKey={viewerActive}
            onChange={setViewerActive}
            onEdit={(targetKey, action) => { if (action === 'remove' && typeof targetKey === 'string') closeViewerForm(Number(targetKey)); }}
            style={{ padding: '4px 8px 0' }}
            items={viewerForms.map(f => {
              const d = viewerData[f.formId];
              const rowN = d?.rows.length || 0;
              return {
                key: String(f.formId),
                label: `${f.formName}（${rowN}）`,
                children: (
                  <div style={{ padding: 8 }}>
                    {!d || d.loading ? (
                      <div style={{ height: 180, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin /></div>
                    ) : d.columns.length === 0 || rowN === 0 ? (
                      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
                    ) : (
                      <Suspense fallback={<div style={{ height: 180, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin /></div>}>
                        {viewerActive === String(f.formId) && (
                          <UniverLedgerGrid
                            key={`viewer-${f.formId}-${rowN}`}
                            columns={d.columns}
                            initialRows={d.rows}
                            lang={viewerLang}
                            readOnly
                            bare
                            extraRows={0}
                            height={Math.min(460, 56 + (rowN + 1) * 28)}
                          />
                        )}
                      </Suspense>
                    )}
                  </div>
                ),
              };
            })}
          />
        </Card>
      )}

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

      <Modal title={t('formFill.newFormTitle')} open={formModalOpen} onCancel={() => setFormModalOpen(false)} onOk={handleCreateForm} confirmLoading={saving} destroyOnHidden width={storageMode === 'managed' ? 540 : 700}>
        <Form form={formForm} layout="vertical">
          <Form.Item label={t('formFill.dataLanding')}>
            <Radio.Group value={storageMode} onChange={e => setStorageMode(e.target.value)} optionType="button" buttonStyle="solid">
              <Radio.Button value="managed">{t('formFill.landingManaged')}</Radio.Button>
              <Radio.Button value="collect" disabled={!isAdmin}>{t('formFill.landingCollect')}</Radio.Button>
              <Radio.Button value="create" disabled={!isAdmin}>{t('formFill.landingCreate')}</Radio.Button>
            </Radio.Group>
            <div style={{ color: '#888', fontSize: 12, marginTop: 6 }}>
              {storageMode === 'managed' ? t('formFill.landingManagedHint')
                : storageMode === 'collect' ? t('formFill.landingCollectHint')
                  : t('formFill.landingCreateHint')}
            </div>
          </Form.Item>

          {storageMode === 'managed' && (
            <Form.Item name="table_config_id" label={t('formFill.relatedManagedTable')} rules={[{ required: true, message: t('formFill.selectRelatedManagedTable') }]}>
              <Select showSearch optionFilterProp="label" options={tableOptions} />
            </Form.Item>
          )}

          {storageMode === 'create' && (
            <Form.Item label={t('formFill.createDatasource')} required>
              <Select value={createDsId} onChange={setCreateDsId} placeholder={t('formFill.selectCreateDatasource')} style={{ width: 280 }}
                options={createDatasources.map(d => ({ label: d.datasource_name, value: d.id }))} />
            </Form.Item>
          )}

          {(storageMode === 'collect' || storageMode === 'create') && (
            <>
              <Form.Item label={t('formColEditor.title')} required tooltip={t('formColEditor.titleHint')}>
                <FormColumnEditor value={collectColumns} onChange={setCollectColumns} />
              </Form.Item>
              <Form.Item name="collect_table_name" label={t('formFill.collectTableName')}>
                <Input placeholder={t('formFill.collectTableNamePh')} />
              </Form.Item>
            </>
          )}

          <Form.Item name="folder_id" label={t('formFill.belongFolder')} rules={[{ required: true, message: t('formFill.selectBelongFolder') }]}>
            <Select options={folderOptions} />
          </Form.Item>
          <Form.Item name="form_name" label={t('formFill.colFormName')} rules={[{ required: true, message: t('formFill.inputFormName') }]}>
            <Input />
          </Form.Item>
          <Form.Item name="status" label={t('formFill.colStatus')}>
            <Select options={[{ label: t('formFill.statusEnabled'), value: 'enabled' }, { label: t('formFill.statusDraft'), value: 'draft' }]} />
          </Form.Item>
          <Form.Item name="form_type" hidden><Input /></Form.Item>
          <Form.Item name="submit_mode" hidden><Input /></Form.Item>
          <Form.Item name="remark" label={t('formFill.remark')}>
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={t('formFill.newTaskTitle')} open={taskModalOpen} onCancel={() => setTaskModalOpen(false)} onOk={handleCreateTask} confirmLoading={saving} destroyOnHidden>
        <Form form={taskForm} layout="vertical">
          <Form.Item name="form_id" label={t('formFill.fillForm')} rules={[{ required: true, message: t('formFill.selectFillForm') }]}>
            <Select options={formOptions} />
          </Form.Item>
          <Form.Item name="task_name" label={t('formFill.colTaskName')} rules={[{ required: true, message: t('formFill.inputTaskName') }]}>
            <Input />
          </Form.Item>
          <Form.Item name="target_folder_ids" label={t('formFill.colFillScope')} rules={[{ required: true, message: t('formFill.selectFillScope') }]}>
            <Select mode="multiple" options={folderOptions} />
          </Form.Item>
          <Form.Item name="status" label={t('formFill.colStatus')}>
            <Select options={[{ label: t('formFill.statusRunning'), value: 'running' }, { label: t('formFill.statusDraft'), value: 'draft' }]} />
          </Form.Item>
          <Form.Item name="cycle_type" label={t('formFill.cycle')}>
            <Select options={taskCycleOptions} />
          </Form.Item>
          <Form.Item name="due_at" label={t('formFill.dueAt')}>
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="submit_policy" hidden><Input /></Form.Item>
          <Form.Item name="remark" label={t('formFill.remark')}>
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={reviewAction === 'approve' ? t('formFill.reviewApproveTitle') : t('formFill.reviewReturnTitle')}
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
          showTechnical
        />
        <Form form={reviewForm} layout="vertical">
          <Form.Item name="comment" label={t('formFill.reviewComment')}>
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('formFill.submissionDetailTitle')}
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
          showTechnical
        />
      </Modal>

      <DetailDrawer
        title={taskDetail?.task_name || t('formFill.taskDetail')}
        subtitle={taskDetail ? t('formFill.taskCodeLabel', { code: taskDetail.task_code }) : undefined}
        open={taskDrawerOpen}
        onClose={closeTaskDetail}
        width={WIDE_DETAIL_DRAWER_WIDTH}
        actions={taskDetail ? (
          <Space wrap>
            <Button icon={<ReloadOutlined />} loading={taskDetailLoading} onClick={() => loadTaskDetailSubmissions(taskDetail)}>
              {t('formFill.refresh')}
            </Button>
            <Button onClick={() => focusTaskSubmissions(taskDetail)}>{t('formFill.viewSubmissions')}</Button>
            <Button type="primary" disabled={!taskDetailStatusCounts.submitted} onClick={() => focusTaskPendingReview(taskDetail)}>
              {t('formFill.pendingReview')}
            </Button>
            {renderTaskStatusAction(taskDetail)}
            <Button onClick={closeTaskDetail}>{t('formFill.close')}</Button>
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
                { key: 'form', label: t('formFill.fillForm'), children: taskDetail.form_name || '-' },
                { key: 'status', label: t('formFill.taskStatus'), children: renderStatus(taskDetail.status) },
                { key: 'folders', label: t('formFill.colFillScope'), span: 2, children: <Space size={4} wrap>{taskDetail.target_folder_ids.map(id => <Tag key={id}>{folderLabel(id)}</Tag>)}</Space> },
                { key: 'policy', label: t('formFill.submitPolicy'), children: taskDetail.submit_policy || '-' },
                { key: 'cycle', label: t('formFill.cycle'), children: taskDetail.cycle_type || '-' },
                { key: 'due', label: t('formFill.dueAt'), children: renderTableTime(taskDetail.due_at) },
                { key: 'period', label: t('formFill.colCurrentPeriod'), children: taskDetail.current_period_label || '-' },
                { key: 'periodDue', label: t('formFill.currentPeriodDue'), children: renderTableTime(taskDetail.current_due_at) },
                { key: 'periodPolicy', label: t('formFill.periodScope'), span: 2, children: taskDetail.current_period_policy || '-' },
                { key: 'latest', label: t('formFill.latestSubmissionLabel'), children: renderTableTime(taskDetailLatestSubmissionAt) },
                { key: 'remark', label: t('formFill.remark'), span: 2, children: taskDetail.remark || '-' },
              ]}
            />
            <Divider titlePlacement="start">{t('formFill.submissionStatusTitle')}</Divider>
            <Space size={6} wrap>
              <Tag color="blue">{t('formFill.totalCount', { count: taskDetailSubmissions.length })}</Tag>
              {TASK_STATUS_ORDER.filter(status => taskDetailStatusCounts[status]).map(status => (
                <Tag key={status} color={STATUS_COLOR[status] || 'default'}>
                  {STATUS_LABEL[status] ? t(STATUS_LABEL[status]) : status} {taskDetailStatusCounts[status]}
                </Tag>
              ))}
              {!taskDetailSubmissions.length ? <Tag>{t('formFill.noSubmission')}</Tag> : null}
            </Space>
            <Divider titlePlacement="start">{t('formFill.periodLedger')}</Divider>
            {taskDetailPeriodSummary?.backfill_count ? (
              <Alert
                type="warning"
                showIcon
                message={t('formFill.taskBackfillAlert', { count: taskDetailPeriodSummary.backfill_count })}
                description={t('formFill.taskBackfillAlertDesc')}
                style={{ marginBottom: 12 }}
              />
            ) : null}
            {renderPeriodLedger(taskDetailPeriodSummary, {
              title: t('formFill.taskPeriodLedger'),
              description: t('formFill.taskPeriodLedgerDesc'),
              onScope: scope => focusSubmissionRecords({ task_id: taskDetail.id, period_scope: scope }),
              onPeriod: periodKey => focusSubmissionRecords({ task_id: taskDetail.id, period_key: periodKey }),
            })}
            <Divider titlePlacement="start">{t('formFill.taskInnerSubmissions')}</Divider>
            <Table
              rowKey="id"
              size="small"
              loading={taskDetailLoading}
              dataSource={taskDetailSubmissions}
              columns={taskDetailSubmissionColumns}
              pagination={false}
              locale={createTableLocale(t('formFill.emptyTaskSubmissions'))}
              scroll={tableScroll(1150)}
            />
          </>
        ) : null}
      </DetailDrawer>
    </div>
  );
}
