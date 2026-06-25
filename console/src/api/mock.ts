// Mock 数据层 —— 形状对齐真实后端,函数签名即未来 axios 调用的签名。
// 联调时把每个函数体换成 client.get(...) 即可,页面不用改。
import type {
  Project, DashboardStats, Datasource, ManagedTable, FieldConfig,
  FormItem, SubmissionItem, TaskItem, FolderNode, TaskProgress,
  SubmissionDetail, DesignField, RemoteTable, Department, UserLite,
  ApprovalFlow, ApprovalFlowInput, ApprovalOverview, ApprovalInstanceItem, ApprovalTaskItem,
} from './types';

const delay = <T>(data: T, ms = 320): Promise<T> =>
  new Promise((resolve) => setTimeout(() => resolve(data), ms));

const PROJECTS: Project[] = [
  { id: 1, project_code: 'PRJ-DEFAULT', project_name: '默认项目', project_type: 'general', status: 'enabled', owner_user: 'admin', is_default: true, remark: '系统默认项目' },
  { id: 2, project_code: 'PRJ-13S', project_name: '十三师政务数据治理', project_type: 'gov', status: 'enabled', owner_user: 'admin', remark: '试点项目' },
  { id: 3, project_code: 'PRJ-AIRPORT', project_name: '机场运行数据归集', project_type: 'gov', status: 'enabled', owner_user: 'operator' },
];

const STATS: Record<number, DashboardStats> = {
  1: { datasource_count: 1, table_count: 6, form_count: 2, task_count: 1, structure_abnormal: 0, today_export: 0, today_import: 0, today_writeback: 0 },
  2: { datasource_count: 3, table_count: 47, form_count: 9, task_count: 6, structure_abnormal: 2, today_export: 4, today_import: 1, today_writeback: 12 },
  3: { datasource_count: 2, table_count: 23, form_count: 5, task_count: 3, structure_abnormal: 0, today_export: 1, today_import: 0, today_writeback: 5 },
};

const DATASOURCES: Datasource[] = [
  { id: 1, datasource_name: '十三师 MySQL', db_type: 'mysql', host: '47.108.26.251', port: 13306, database_name: 'xjsss', status: 'enabled', online: true, managed_count: 23, last_test_status: 'success', last_test_at: '2026-06-18 09:12' },
  { id: 2, datasource_name: '统计局 PostgreSQL', db_type: 'postgresql', host: '10.0.3.21', port: 5432, database_name: 'stat', status: 'enabled', online: true, managed_count: 18, last_test_status: 'success', last_test_at: '2026-06-18 08:40' },
  { id: 3, datasource_name: '财政专网 达梦', db_type: 'dm', host: '10.0.5.7', port: 5236, database_name: 'FIN', status: 'enabled', online: false, managed_count: 6, last_test_status: 'fail', last_test_at: '2026-06-17 19:02' },
];

const TABLES: ManagedTable[] = [
  { id: 101, datasource_id: 1, datasource_name: '十三师 MySQL', db_name: 'xjsss', table_name: 'gov_approval', table_alias: '办件记录', table_comment: '政务办理事项主表', field_count: 18, primary_key_fields: 'approval_id', origin: 'onboarded', structure_check_status: 'normal', folder_id: 321 },
  { id: 102, datasource_id: 1, datasource_name: '十三师 MySQL', db_name: 'xjsss', table_name: 'dict_department', table_alias: '部门字典', table_comment: '组织机构与部门编码', field_count: 6, primary_key_fields: 'dept_code', origin: 'onboarded', structure_check_status: 'normal', folder_id: 322 },
  { id: 103, datasource_id: 1, datasource_name: '十三师 MySQL', db_name: 'xjsss', table_name: 'yjzl_dp_zb', table_alias: '应急指挥大屏指标', table_comment: '大屏展示指标汇总', field_count: 24, primary_key_fields: 'stat_date,indicator_code', origin: 'onboarded', structure_check_status: 'changed', folder_id: 311 },
  { id: 104, datasource_id: 1, datasource_name: '十三师 MySQL', db_name: 'xjsss', table_name: 'fb_collect_weekly', table_alias: '周报采集表', table_comment: '平台采集库自建', field_count: 9, primary_key_fields: 'id', origin: 'collection', structure_check_status: 'normal', folder_id: null },
  { id: 105, datasource_id: 2, datasource_name: '统计局 PostgreSQL', db_name: 'stat', table_name: 'pop_register', table_alias: '人口登记', table_comment: '常住人口登记表', field_count: 31, primary_key_fields: 'reg_id', origin: 'onboarded', structure_check_status: 'normal', folder_id: 322 },
  { id: 106, datasource_id: 2, datasource_name: '统计局 PostgreSQL', db_name: 'stat', table_name: 'gdp_quarter', table_alias: '季度GDP', table_comment: '分季度经济指标', field_count: 14, primary_key_fields: 'year,quarter', origin: 'onboarded', structure_check_status: 'error', folder_id: null },
  { id: 107, datasource_id: 2, datasource_name: '统计局 PostgreSQL', db_name: 'stat', table_name: 'road_flow', table_alias: '路网流量', table_comment: '道路断面流量', field_count: 12, primary_key_fields: 'stat_time,road_id', origin: 'onboarded', structure_check_status: 'normal', folder_id: 311 },
  { id: 108, datasource_id: 1, datasource_name: '十三师 MySQL', db_name: 'xjsss', table_name: 'air_quality', table_alias: '空气质量', table_comment: '空气质量监测站数据', field_count: 15, primary_key_fields: 'stat_time,station_id', origin: 'onboarded', structure_check_status: 'normal', folder_id: 312 },
];

const FIELDS: FieldConfig[] = [
  { id: 1, field_name: 'approval_id', field_alias: '办件编号', db_data_type: 'varchar(32)', remark: '业务唯一编号', is_displayed: 1, is_editable: 0, is_required: 1, is_primary_key: 1, sensitivity_level: 'normal' },
  { id: 2, field_name: 'project_name', field_alias: '项目名称', db_data_type: 'varchar(128)', remark: '', is_displayed: 1, is_editable: 1, is_required: 1, is_primary_key: 0, sensitivity_level: 'normal' },
  { id: 3, field_name: 'approver_dept', field_alias: '审批部门', db_data_type: 'varchar(64)', remark: '取部门字典 dept_code', is_displayed: 1, is_editable: 1, is_required: 1, is_primary_key: 0, sensitivity_level: 'normal' },
  { id: 4, field_name: 'applicant_idcard', field_alias: '申请人证件号', db_data_type: 'varchar(18)', remark: '脱敏展示', is_displayed: 1, is_editable: 1, is_required: 0, is_primary_key: 0, sensitivity_level: 'high_sensitive' },
  { id: 5, field_name: 'project_budget', field_alias: '项目预算', db_data_type: 'decimal(14,2)', remark: '单位:元,保留2位', is_displayed: 1, is_editable: 1, is_required: 0, is_primary_key: 0, sensitivity_level: 'sensitive' },
  { id: 6, field_name: 'approved_date', field_alias: '审批日期', db_data_type: 'date', remark: '', is_displayed: 1, is_editable: 1, is_required: 1, is_primary_key: 0, sensitivity_level: 'normal' },
  { id: 7, field_name: 'created_at', field_alias: '创建时间', db_data_type: 'datetime', remark: '系统字段', is_displayed: 0, is_editable: 0, is_required: 0, is_primary_key: 0, sensitivity_level: 'normal' },
];

const FORMS: FormItem[] = [
  { id: 1, form_code: 'FM-001', form_name: '周项目审批单', table_alias: '办件记录', storage_mode: 'managed', design_mode: 'designer', submit_mode: 'review_writeback', multi_row_enabled: 0, status: 'published', submission_total: 42 },
  { id: 2, form_code: 'FM-002', form_name: '部门周报采集', table_alias: '周报采集表', storage_mode: 'collect', design_mode: 'designer', submit_mode: 'review_writeback', multi_row_enabled: 1, status: 'published', submission_total: 18 },
  { id: 3, form_code: 'FM-003', form_name: '应急指标直报', table_alias: '应急指挥大屏指标', storage_mode: 'managed', design_mode: 'schema', submit_mode: 'direct', multi_row_enabled: 1, status: 'draft', submission_total: 0 },
];

const SUBMISSIONS: SubmissionItem[] = [
  { id: 1, submission_code: 'SUB-20260618-001', form_name: '周项目审批单', submitter_user: '张办公室', status: 'written_back', operation_type: 'insert', period_label: '2026-W25', submitted_at: '2026-06-18 10:21' },
  { id: 2, submission_code: 'SUB-20260618-002', form_name: '周项目审批单', submitter_user: '李财政', status: 'approved', operation_type: 'update', period_label: '2026-W25', submitted_at: '2026-06-18 11:03' },
  { id: 3, submission_code: 'SUB-20260618-003', form_name: '部门周报采集', submitter_user: '王统计', status: 'submitted', operation_type: '-', period_label: '2026-W25', submitted_at: '2026-06-18 14:30' },
  { id: 4, submission_code: 'SUB-20260617-009', form_name: '周项目审批单', submitter_user: '赵建设', status: 'returned', operation_type: '-', period_label: '2026-W24', submitted_at: '2026-06-17 16:45' },
];

const TASKS: TaskItem[] = [
  { id: 1, task_code: 'TASK-001', task_name: '本周项目审批填报', form_name: '周项目审批单', form_names: ['周项目审批单', '部门周报采集'], form_ids: [1, 2], cycle_type: 'weekly', due_at: '2026-06-20 18:00', status: 'running', target_folders: ['办公室', '财政局', '建设局'], completion_rate: 0.67, completed_count: 2, target_total: 3, overdue: false },
  { id: 2, task_code: 'TASK-002', task_name: '部门周报归集', form_name: '部门周报采集', form_ids: [2], cycle_type: 'weekly', due_at: '2026-06-19 12:00', status: 'running', target_folders: ['办公室', '统计局'], completion_rate: 0.5, completed_count: 1, target_total: 2, overdue: true },
  { id: 3, task_code: 'TASK-003', task_name: '6月应急指标月报', form_name: '应急指标直报', form_ids: [3], cycle_type: 'monthly', due_at: '2026-06-30 18:00', status: 'draft', target_folders: ['应急办'], completion_rate: 0, completed_count: 0, target_total: 1, overdue: false },
];

const FOLDERS: FolderNode[] = [
  // 数据目录:专题 / 子模块(与项目绑定,可跨库归类)
  { id: 31, parent_id: null, folder_name: 'IOC 综合态势', folder_type: 'topic' },
  { id: 311, parent_id: 31, folder_name: '交通', folder_type: 'module' },
  { id: 312, parent_id: 31, folder_name: '环境', folder_type: 'module' },
  { id: 32, parent_id: null, folder_name: '政务服务', folder_type: 'topic' },
  { id: 321, parent_id: 32, folder_name: '办件', folder_type: 'module' },
  { id: 322, parent_id: 32, folder_name: '基础字典', folder_type: 'module' },
  // 部门目录(任务指派用)
  { id: 21, parent_id: null, folder_name: '办公室', folder_type: 'dept' },
  { id: 22, parent_id: null, folder_name: '财政局', folder_type: 'dept' },
  { id: 23, parent_id: null, folder_name: '建设局', folder_type: 'dept' },
  { id: 24, parent_id: null, folder_name: '统计局', folder_type: 'dept' },
  { id: 25, parent_id: null, folder_name: '应急办', folder_type: 'dept' },
];

const TASK_PROGRESS: Record<number, TaskProgress> = {
  1: {
    task_id: 1, period_label: '2026-W25', period_start: '2026-06-16', period_end: '2026-06-22', due_at: '2026-06-20 18:00', overdue: false,
    target_total: 3, completed_count: 2, completion_rate: 0.67,
    departments: [
      { folder_id: 21, folder_name: '办公室', status: 'written_back', submitter: '张办公室', submitted_at: '2026-06-18 10:21', submission_id: 1 },
      { folder_id: 22, folder_name: '财政局', status: 'approved', submitter: '李财政', submitted_at: '2026-06-18 11:03', submission_id: 2 },
      { folder_id: 23, folder_name: '建设局', status: 'pending' },
    ],
  },
  2: {
    task_id: 2, period_label: '2026-W25', period_start: '2026-06-16', period_end: '2026-06-22', due_at: '2026-06-19 12:00', overdue: true,
    target_total: 2, completed_count: 1, completion_rate: 0.5,
    departments: [
      { folder_id: 21, folder_name: '办公室', status: 'written_back', submitter: '王办公', submitted_at: '2026-06-18 09:40' },
      { folder_id: 24, folder_name: '统计局', status: 'overdue' },
    ],
  },
  3: {
    task_id: 3, period_label: '2026-06', period_start: '2026-06-01', period_end: '2026-06-30', due_at: '2026-06-30 18:00', overdue: false,
    target_total: 1, completed_count: 0, completion_rate: 0,
    departments: [{ folder_id: 25, folder_name: '应急办', status: 'pending' }],
  },
};

// ① 提交明细(实际填了什么)
const SUBMISSION_DETAILS: Record<number, SubmissionDetail> = {
  1: {
    id: 1, submission_code: 'SUB-20260618-001', form_name: '周项目审批单', submitter_user: '张办公室', status: 'written_back', operation_type: 'insert', period_label: '2026-W25',
    fields: [
      { field_key: 'approval_id', label: '办件编号', value: 'BJ-2026-0625-014', is_pk: true },
      { field_key: 'project_name', label: '项目名称', value: '政务大厅改造' },
      { field_key: 'approver_dept', label: '审批部门', value: '办公室' },
      { field_key: 'project_budget', label: '项目预算', value: '1,280,000.00' },
      { field_key: 'approved_date', label: '审批日期', value: '2026-06-18' },
    ],
  },
  2: {
    id: 2, submission_code: 'SUB-20260618-002', form_name: '周项目审批单', submitter_user: '李财政', status: 'approved', operation_type: 'update', period_label: '2026-W25',
    fields: [
      { field_key: 'approval_id', label: '办件编号', value: 'BJ-2026-0610-003', is_pk: true },
      { field_key: 'project_name', label: '项目名称', value: '财政专网升级' },
      { field_key: 'approver_dept', label: '审批部门', value: '财政局' },
      { field_key: 'project_budget', label: '项目预算', value: '560,000.00' },
      { field_key: 'approved_date', label: '审批日期', value: '2026-06-17' },
    ],
  },
  3: {
    id: 3, submission_code: 'SUB-20260618-003', form_name: '部门周报采集', submitter_user: '王统计', status: 'submitted', operation_type: '-', period_label: '2026-W25',
    fields: [
      { field_key: 'week', label: '周次', value: '2026-W25' },
      { field_key: 'dept', label: '部门', value: '统计局' },
      { field_key: 'summary', label: '本周小结', value: '完成季度数据初核' },
    ],
  },
  4: {
    id: 4, submission_code: 'SUB-20260617-009', form_name: '周项目审批单', submitter_user: '赵建设', status: 'returned', operation_type: '-', period_label: '2026-W24',
    fields: [
      { field_key: 'approval_id', label: '办件编号', value: '' , is_pk: true },
      { field_key: 'project_name', label: '项目名称', value: '道路绿化(被退回:缺预算)' },
      { field_key: 'approver_dept', label: '审批部门', value: '建设局' },
    ],
  },
};

// ② 表单设计字段
const DESIGNS: Record<number, DesignField[]> = {
  1: [
    { field_key: 'approval_id', label: '办件编号', db_type: 'varchar(32)', is_pk: 1, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'project_name', label: '项目名称', db_type: 'varchar(128)', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'approver_dept', label: '审批部门', db_type: 'varchar(64)', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'project_budget', label: '项目预算', db_type: 'decimal(14,2)', is_pk: 0, is_required: 0, is_readonly: 0, is_visible: 1 },
    { field_key: 'approved_date', label: '审批日期', db_type: 'date', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'created_at', label: '创建时间', db_type: 'datetime', is_pk: 0, is_required: 0, is_readonly: 1, is_visible: 0 },
  ],
  2: [
    { field_key: 'week', label: '周次', db_type: 'varchar(16)', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'dept', label: '部门', db_type: 'varchar(64)', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'summary', label: '本周小结', db_type: 'varchar(500)', is_pk: 0, is_required: 0, is_readonly: 0, is_visible: 1 },
  ],
  3: [
    { field_key: 'stat_date', label: '统计日期', db_type: 'date', is_pk: 1, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'indicator_code', label: '指标编码', db_type: 'varchar(32)', is_pk: 1, is_required: 1, is_readonly: 0, is_visible: 1 },
    { field_key: 'value', label: '指标值', db_type: 'decimal(18,2)', is_pk: 0, is_required: 1, is_readonly: 0, is_visible: 1 },
  ],
};

// ③ 远端物理表(纳管向导)
const REMOTE: Record<number, RemoteTable[]> = {
  1: [
    { table_name: 'gov_approval', table_comment: '政务办理事项主表', row_count: 12044, is_managed: true },
    { table_name: 'dict_department', table_comment: '部门字典', row_count: 86, is_managed: true },
    { table_name: 'yjzl_dp_zb', table_comment: '大屏展示指标汇总', row_count: 8800, is_managed: true },
    { table_name: 'air_quality', table_comment: '空气质量监测站数据', row_count: 23110, is_managed: true },
    { table_name: 'gov_handle_log', table_comment: '办件流转日志', row_count: 50231, is_managed: false },
    { table_name: 'citizen_feedback', table_comment: '群众反馈记录', row_count: 3320, is_managed: false },
    { table_name: 'staff_account', table_comment: '人员账号', row_count: 412, is_managed: false },
    { table_name: 'dict_region', table_comment: '行政区划字典', row_count: 168, is_managed: false },
  ],
  2: [
    { table_name: 'pop_register', table_comment: '常住人口登记表', row_count: 980233, is_managed: true },
    { table_name: 'gdp_quarter', table_comment: '分季度经济指标', row_count: 240, is_managed: true },
    { table_name: 'road_flow', table_comment: '道路断面流量', row_count: 1503400, is_managed: true },
    { table_name: 'enterprise_reg', table_comment: '企业登记', row_count: 45120, is_managed: false },
    { table_name: 'price_index', table_comment: '物价指数', row_count: 720, is_managed: false },
  ],
  3: [
    { table_name: 'fin_budget', table_comment: '财政预算', row_count: 5200, is_managed: false },
    { table_name: 'fin_payment', table_comment: '财政支付', row_count: 88400, is_managed: false },
  ],
};

export const fetchProjects = () => delay(PROJECTS);
export const fetchTaskProgress = (taskId: number) => delay(TASK_PROGRESS[taskId] ?? TASK_PROGRESS[1]);
export const fetchSubmissionDetail = (id: number) => delay(SUBMISSION_DETAILS[id] ?? SUBMISSION_DETAILS[1]);
// 台账填报:库表当前/历史数据(默认锁定)
const FORM_ROWS: Record<number, Array<Record<string, string>>> = {
  1: [
    { approval_id: 'BJ-2026-0610-003', project_name: '财政专网升级', approver_dept: '财政局', project_budget: '560,000.00', approved_date: '2026-06-17' },
    { approval_id: 'BJ-2026-0612-007', project_name: '老旧小区改造', approver_dept: '建设局', project_budget: '3,200,000.00', approved_date: '2026-06-15' },
    { approval_id: 'BJ-2026-0618-014', project_name: '政务大厅改造', approver_dept: '办公室', project_budget: '1,280,000.00', approved_date: '2026-06-18' },
  ],
  2: [
    { week: '2026-W24', dept: '办公室', summary: '完成季度数据归档' },
    { week: '2026-W24', dept: '统计局', summary: '季度数据初核完成' },
  ],
  3: [
    { stat_date: '2026-06-17', indicator_code: 'AQI', value: '62.00' },
    { stat_date: '2026-06-17', indicator_code: 'PM25', value: '35.00' },
  ],
};

// 已纳管表里"还没加进表单"的可用数据列(managed 模式加字段用)
const AVAILABLE_COLUMNS: Record<number, { field_key: string; label: string; db_type: string }[]> = {
  1: [
    { field_key: 'applicant_idcard', label: '申请人证件号', db_type: 'varchar(18)' },
    { field_key: 'handler', label: '经办人', db_type: 'varchar(64)' },
    { field_key: 'remarks', label: '备注', db_type: 'varchar(500)' },
  ],
  2: [{ field_key: 'remark', label: '备注', db_type: 'varchar(255)' }],
  3: [{ field_key: 'source', label: '数据来源', db_type: 'varchar(64)' }],
};

export const fetchFormDesign = (formId: number) => delay(DESIGNS[formId] ?? DESIGNS[1]);
export const fetchAvailableColumns = (formId: number) => delay(AVAILABLE_COLUMNS[formId] ?? AVAILABLE_COLUMNS[1]);
export const fetchFormRows = (formId: number) => delay(FORM_ROWS[formId] ?? []);
export const fetchRemoteTables = (dsId: number, _dbName?: string) => delay(REMOTE[dsId] ?? [], 500);
export const fetchDashboard = (projectId: number) => delay(STATS[projectId] ?? STATS[1]);
export const fetchDatasources = (_projectId: number) => delay(DATASOURCES);
export const fetchTables = (_projectId: number) => delay(TABLES);
export const fetchTable = (id: number) => delay(TABLES.find((t) => t.id === id) ?? TABLES[0]);
export const fetchFields = (_tableId: number) => delay(FIELDS);
export const fetchForms = (_projectId: number) => delay(FORMS);
export const fetchSubmissions = (_projectId: number) => delay(SUBMISSIONS);
export const fetchTasks = (_projectId: number) => delay(TASKS);
export const fetchFolders = (_projectId: number) => delay(FOLDERS);

// ── 组织部门(v6 审批管理 P1) ──
const DEPT_USERS: UserLite[] = [
  { id: 1, username: 'admin', display_name: '系统管理员', role: 'superadmin' },
  { id: 2, username: 'zhangming', display_name: '张明', role: 'operator' },
  { id: 3, username: 'lihua', display_name: '李华', role: 'operator' },
];
const DEPARTMENTS: Department[] = [
  { id: 1, parent_id: null, dept_name: '市政府办公室', dept_code: 'GOV', path: '/a1/', leader_user_id: 1, leader_name: '系统管理员', sort_no: 0, status: 'enabled' },
  { id: 2, parent_id: 1, dept_name: '财政局', dept_code: 'CZ', path: '/a1/b1/', leader_user_id: 2, leader_name: '张明', sort_no: 0, status: 'enabled' },
  { id: 3, parent_id: 2, dept_name: '预算科', path: '/a1/b1/c1/', leader_user_id: null, leader_name: null, sort_no: 0, status: 'enabled' },
  { id: 4, parent_id: 1, dept_name: '住房城乡建设局', dept_code: 'JS', path: '/a1/b2/', leader_user_id: 3, leader_name: '李华', sort_no: 0, status: 'enabled' },
];
export const fetchDepartments = () => delay(DEPARTMENTS);
export const fetchUsers = () => delay(DEPT_USERS);
export const createDepartment = (body: any) =>
  delay({ id: Math.floor(Math.random() * 1e6), parent_id: body.parent_id ?? null, dept_name: body.dept_name, dept_code: body.dept_code ?? null, path: '/mock/', leader_user_id: body.leader_user_id ?? null, leader_name: null, sort_no: 0, status: 'enabled', remark: body.remark ?? null } as Department);
export const updateDepartment = (id: number, patch: any) =>
  delay({ ...(DEPARTMENTS.find((d) => d.id === id) ?? DEPARTMENTS[0]), ...patch } as Department);
export const moveDepartment = (id: number, parentId: number | null) =>
  delay({ ...(DEPARTMENTS.find((d) => d.id === id) ?? DEPARTMENTS[0]), parent_id: parentId } as Department);
export const deleteDepartment = (_id: number) => delay({ deleted_department_count: 1 });

// ── 审批流定义(v6 审批管理 P2.1) ──
const APPROVAL_FLOWS: ApprovalFlow[] = [
  {
    id: 1, flow_name: '填报回写两级审批', biz_type: 'fill_writeback', scope_type: 'global',
    scope_id: null, status: 'enabled', is_default: 1, remark: '默认回写审批流', node_count: 2,
    nodes: [
      { id: 11, node_key: 'n0', node_type: 'approval', node_name: '部门负责人审批', seq: 0, approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' },
      { id: 12, node_key: 'n1', node_type: 'approval', node_name: '局领导审批', seq: 1, approver_source: 'role', approver_value: ['admin'], multi_mode: 'any', reject_strategy: 'to_prev' },
    ],
    edges: [{ source_node_key: 'n0', target_node_key: 'n1', condition: null, sort_no: 0 }],
  },
  {
    id: 2, flow_name: '大额填报条件审批（含会签）', biz_type: 'fill_writeback', scope_type: 'global',
    scope_id: null, status: 'enabled', is_default: 0, remark: '金额>1万走双签,否则直批', node_count: 4,
    nodes: [
      { id: 21, node_key: 'c0', node_type: 'condition', node_name: '金额判定', seq: 0, approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' },
      { id: 22, node_key: 'a1', node_type: 'approval', node_name: '财务+分管会签', seq: 1, approver_source: 'role', approver_value: ['admin', 'operator'], multi_mode: 'all', reject_strategy: 'to_initiator' },
      { id: 23, node_key: 'a2', node_type: 'approval', node_name: '部门负责人直批', seq: 2, approver_source: 'dept_leader', approver_value: [], multi_mode: 'any', reject_strategy: 'to_initiator' },
    ],
    edges: [
      { source_node_key: 'c0', target_node_key: 'a1', condition: { op: 'and', rules: [{ var: 'amount', cmp: 'gt', value: '10000' }] }, sort_no: 0 },
      { source_node_key: 'c0', target_node_key: 'a2', condition: null, sort_no: 1 },
    ],
  },
];
export const fetchApprovalFlows = (_bizType?: string) => delay(APPROVAL_FLOWS.map((f) => ({ ...f, nodes: undefined, edges: undefined })));
export const fetchApprovalFlow = (id: number) => delay(APPROVAL_FLOWS.find((f) => f.id === id) ?? APPROVAL_FLOWS[0]);
export const createApprovalFlow = (body: ApprovalFlowInput) =>
  delay({ id: Math.floor(Math.random() * 1e6), scope_type: 'global', scope_id: null, status: 'enabled', is_default: body.is_default ?? 0, remark: body.remark ?? null, ...body, node_count: body.nodes.length } as ApprovalFlow);
export const updateApprovalFlow = (id: number, patch: Partial<ApprovalFlowInput>) =>
  delay({ ...(APPROVAL_FLOWS.find((f) => f.id === id) ?? APPROVAL_FLOWS[0]), ...patch, node_count: patch.nodes?.length ?? APPROVAL_FLOWS[0].node_count } as ApprovalFlow);
export const deleteApprovalFlow = (_id: number) => delay(undefined as void);

// ── 审批中心读(v6 审批管理 P2.3) ──
const APPROVAL_INSTANCES: ApprovalInstanceItem[] = [
  { id: 1, biz_type: 'fill_writeback', biz_type_label: '填报回写', biz_target_type: 'submission', biz_target_id: 12, status: 'running', current_seq: 0, total_nodes: 2, flow_id: 1, flow_name: '填报回写两级审批', initiator_user: 'filler', form_name: '指标月报', submitter_user: 'filler', started_at: '2026-06-23 09:10', finished_at: null },
  { id: 2, biz_type: 'fill_writeback', biz_type_label: '填报回写', biz_target_type: 'submission', biz_target_id: 9, status: 'approved', current_seq: 1, total_nodes: 1, flow_id: null, flow_name: '默认单节点', initiator_user: 'zhangming', form_name: '人口快报', submitter_user: 'zhangming', started_at: '2026-06-22 14:00', finished_at: '2026-06-22 15:20' },
];
const MY_TASKS: ApprovalTaskItem[] = [
  { ...APPROVAL_INSTANCES[0], task_id: 11, node_name: '部门负责人审批', node_seq: 0 },
];
export const fetchApprovalOverview = () => delay({ running: 1, approved: 1, returned: 0, rejected: 0, total: 2 } as ApprovalOverview);
export const fetchApprovalInstances = (status?: string) => delay(status ? APPROVAL_INSTANCES.filter((i) => i.status === status) : APPROVAL_INSTANCES);
export const fetchMyApprovalTasks = () => delay(MY_TASKS);

// ── 关于系统:版本/检查更新(mock 无后端,返回本地版本) ──
export const checkUpdate = () =>
  delay({ current_version: '5.4.2', latest_version: null, has_update: false } as import('./types').UpdateInfo);
