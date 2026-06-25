// 类型按现有后端响应形状定义(见 docs/新前端-四模块产品设计方案.md 的 API 映射)。
// 当前由 mock 提供;后续把 mock 换成 axios 调用,类型不变。

export interface Project {
  id: number;
  project_code: string;
  project_name: string;
  project_type: string;
  status: string;
  owner_user: string;
  is_default?: boolean;
  remark?: string;
}

// 能力开关(Capability)管理项,对齐后端 GET /api/capability/all。
export interface CapabilityItem {
  cap_key: string;
  name: string;
  l1: string;
  l2: string;
  default_enabled: boolean;
  enabled: boolean;
  updated_by: number | null;
  updated_at: string | null;
  note: string | null;
  deprecated: boolean;
}

export interface DashboardStats {
  datasource_count: number;
  table_count: number;
  form_count: number; // 前端由 /forms.length 拼;mock 直接给
  task_count: number; // 前端由 /tasks.length 拼;mock 直接给
  structure_abnormal: number;
  today_export: number;
  today_import: number;
  today_writeback: number;
}

export interface Datasource {
  id: number;
  datasource_name: string;
  db_type: string;
  host: string;
  port: number;
  database_name: string;
  status: string;
  online?: boolean;
  managed_count: number;
  last_test_status?: 'success' | 'fail';
  last_test_at?: string;
}

// 新建/编辑数据源的提交载荷(对齐后端 DatasourceCreate/Update;编辑时 password 留空=不改)。
export interface DatasourceInput {
  datasource_name: string;
  db_type: string;
  host?: string;
  port?: number;
  database_name?: string;
  schema_name?: string;
  username?: string;
  password?: string;
  status?: string;
  remark?: string;
}

export interface ManagedTable {
  id: number;
  datasource_id: number;
  datasource_name: string;
  db_name: string;
  table_name: string;
  table_alias: string; // 中文名
  table_comment: string; // 库表中文备注
  field_count: number;
  primary_key_fields: string;
  origin: 'onboarded' | 'collection' | 'created';
  structure_check_status: 'normal' | 'changed' | 'error';
  folder_id?: number | null;
}

export interface FieldConfig {
  id: number;
  field_name: string; // 字段名
  field_alias: string; // 字段中文
  db_data_type: string;
  remark: string; // 口径备注
  is_displayed: number;
  is_editable: number;
  is_required: number;
  is_primary_key: number;
  sensitivity_level: 'normal' | 'sensitive' | 'high_sensitive';
}

// 结构巡检·列级差异(对齐后端 GET /table-config/{id}/structure-diff)。
export interface StructureDiffColumn {
  field_name: string;
  field_alias?: string | null;
  db_data_type?: string | null;
  saved_type?: string | null;
  live_type?: string | null;
  is_primary_key?: number;
  column_comment?: string | null;
}
export interface StructureDiff {
  table_config_id: number;
  table_name: string;
  table_alias: string;
  datasource_name?: string | null;
  structure_check_status: string;
  last_structure_check_at?: string | null;
  saved_count: number;
  live_count: number;
  summary: { added: number; removed: number; type_changed: number };
  added: StructureDiffColumn[];
  removed: StructureDiffColumn[];
  type_changed: StructureDiffColumn[];
}

export interface FormItem {
  id: number;
  form_code: string;
  form_name: string;
  table_alias: string;
  storage_mode: 'managed' | 'collect' | 'create';
  design_mode: 'schema' | 'designer';
  submit_mode: 'review_writeback' | 'direct' | 'draft_only';
  multi_row_enabled: number;
  status: string;
  submission_total: number;
}

export interface SubmissionItem {
  id: number;
  submission_code: string;
  form_name: string;
  submitter_user: string;
  status: 'draft' | 'submitted' | 'returned' | 'approved' | 'written_back';
  operation_type: 'insert' | 'update' | '-';
  period_label: string;
  submitted_at: string;
}

// 批量台账提交:一次提交多行,走批次审批 + 批量回写。
export type BatchStatus =
  | 'draft' | 'submitted' | 'approved' | 'returned' | 'partially_returned'
  | 'written_back' | 'partially_written_back' | 'failed';

export interface BatchItem {
  id: number;
  batch_code: string;
  status: BatchStatus;
  form_id: number;
  form_name?: string;
  submitter_user: string;
  row_total: number;
  row_draft: number;
  row_submitted: number;
  row_approved: number;
  row_written_back: number;
  row_failed: number;
  submitted_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
  writeback_batch_no: string | null;
  backup_version_no: string | null;
}

export interface BatchRow {
  id: number;
  row_no: number;
  row_status: string;
  row_pk_value: string | null;
  operation_type: string | null;
  data: Record<string, any>;
  error_message: string | null;
}

export interface BatchDetail extends BatchItem {
  rows: BatchRow[];
}

export interface TaskItem {
  id: number;
  task_ids?: number[]; // 后端单表单任务,前端按任务名聚合后这一行背后的 N 条后端 task id
  task_code: string;
  task_name: string;
  form_name: string; // 单表兼容
  form_names?: string[]; // 一次下发多张表(展示)
  form_ids?: number[]; // 一次下发多张表(打开填报用)

  cycle_type: 'once' | 'daily' | 'weekly' | 'monthly';
  due_at: string;
  due_at_raw?: string | null; // 未格式化的截止(编辑回填用)
  status: 'draft' | 'running' | 'closed';
  target_folders: string[]; // 部门名
  target_folder_ids?: number[]; // 部门 id(编辑回填用)
  submit_policy?: string;
  remark?: string | null;
  completion_rate: number; // 0..1
  completed_count: number;
  target_total: number;
  overdue: boolean;
}

// 新建任务提交:多选表单 → 后端拆成 N 条单表单 task。
export interface TaskInput {
  task_name: string;
  form_ids: number[];
  target_folder_ids: number[];
  cycle_type: string;
  due_at?: string; // 朴素本地 ISO(YYYY-MM-DDTHH:mm:ss)
  submit_policy?: string;
  remark?: string;
}

export interface FolderNode {
  id: number;
  parent_id: number | null;
  folder_name: string;
  folder_type: string;
}

// 组织部门(v6 审批管理 P1)。组织级 master data,不绑 project。
export interface Department {
  id: number;
  parent_id: number | null;
  dept_name: string;
  dept_code?: string | null;
  path: string;
  leader_user_id?: number | null;
  leader_name?: string | null;
  sort_no: number;
  status: string; // enabled / disabled
  remark?: string | null;
}

export interface DepartmentInput {
  dept_name?: string;
  parent_id?: number | null;
  dept_code?: string | null;
  leader_user_id?: number | null; // 显式 null = 清空负责人
  sort_no?: number;
  status?: string;
  remark?: string | null;
}

export interface UserLite {
  id: number;
  username: string;
  display_name?: string | null;
  role: string;
}

// 审批流定义(v6 审批管理 P2.1 流程编辑 + P3.2 非线性图)
export interface FlowNode {
  id?: number;
  _key?: string; // 仅前端:节点稳定 React key
  node_key?: string; // 图稳定 id(approval/condition/parallel_*/end)
  node_type?: string; // approval / condition / parallel_fork / parallel_join / end
  node_name: string;
  seq?: number;
  approver_source: string; // role / dept_leader / specified_user / initiator
  approver_value: string[];
  multi_mode: string; // any(或签) / all(会签)
  reject_strategy: string; // to_initiator / to_prev
}

export interface FlowEdge {
  id?: number | null;
  source_node_key: string;
  target_node_key: string;
  condition?: { op: string; rules: { var: string; cmp: string; value: any }[] } | null;
  sort_no?: number;
}

export interface ApprovalFlow {
  id: number;
  flow_name: string;
  biz_type: string; // fill_writeback / fill_revise / ops_writeback / generic
  scope_type: string; // global / form / dept
  scope_id?: number | null;
  status: string; // enabled / disabled
  is_default: number; // 0/1
  remark?: string | null;
  node_count: number;
  nodes?: FlowNode[];
  edges?: FlowEdge[];
}

export interface ApprovalFlowInput {
  flow_name: string;
  biz_type: string;
  scope_type?: string;
  scope_id?: number | null;
  status?: string;
  is_default?: number;
  remark?: string | null;
  nodes: FlowNode[];
  edges?: FlowEdge[] | null; // 给了 = 非线性图;null/省略 = 线性
}

// 审批中心读模型(v6 审批管理 P2.3:我的待办 + 审批总览)
export interface ApprovalOverview {
  running: number; approved: number; returned: number; rejected: number; total: number;
}

export interface ApprovalInstanceItem {
  id: number;
  biz_type: string;
  biz_type_label: string;
  biz_target_type: string; // submission / batch
  biz_target_id: number;
  status: string; // running / approved / returned / rejected
  current_seq: number;
  total_nodes: number;
  flow_id: number | null;
  flow_name: string | null;
  initiator_user: string | null;
  form_name: string | null;
  submitter_user: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ApprovalTaskItem extends ApprovalInstanceItem {
  task_id: number;
  node_name: string | null;
  node_seq: number;
}

// 任务进度:按部门(folder)铺开的"谁填了什么"维度
export type DeptFillStatus = 'pending' | 'draft' | 'submitted' | 'approved' | 'written_back' | 'overdue';

export interface DeptProgress {
  folder_id: number;
  folder_name: string;
  status: DeptFillStatus;
  submitter?: string;
  submitted_at?: string;
  submission_id?: number;
}

export interface TaskProgress {
  task_id: number;
  period_label: string;
  period_start: string;
  period_end: string;
  due_at: string;
  overdue: boolean;
  target_total: number;
  completed_count: number;
  completion_rate: number;
  departments: DeptProgress[];
}

// ① 任务/记录 → 实际填报内容
export interface SubmissionField {
  field_key: string;
  label: string;
  value: string;
  is_pk?: boolean;
}
export interface SubmissionDetail {
  id: number;
  submission_code: string;
  form_name: string;
  submitter_user: string;
  status: SubmissionItem['status'];
  operation_type: 'insert' | 'update' | '-';
  period_label: string;
  fields: SubmissionField[];
}

// ② 表单设计字段(is_* 统一用 0/1)
export interface DesignField {
  field_key: string;
  label: string;
  db_type: string;
  is_pk: number;
  is_required: number;
  is_readonly: number;
  is_visible: number;
}

// 保存表单设计版本的提交载荷(对齐后端 form-design FieldDefRequest / ValidationRuleRequest)。
export interface DesignFieldInput {
  field_key: string;
  label: string;
  field_type: string;
  is_required: boolean;
  is_readonly: boolean;
  is_visible: boolean;
  enum_values?: string[];
}
export interface DesignValidationInput {
  field_key: string;
  rule_type: 'enum' | 'range' | 'format';
  config: Record<string, unknown>;
}

// ③ 纳管向导:远端物理表
export interface RemoteTable {
  table_name: string;
  table_comment: string;
  row_count: number;
  is_managed: boolean;
}

// 纳管提交:选中的远端表 + 中文名(主键由后端 remote-preview 反查)
export interface OnboardTableInput {
  table_name: string;
  table_alias?: string;
  table_comment?: string;
}

// 版本回退:整表备份版本(改前快照)
export interface BackupVersion {
  id: number;
  backup_version_no: string;
  table_name: string;
  table_alias?: string | null;
  datasource_name?: string | null;
  record_count: number;
  backup_time: string;
  trigger_type: string;
  related_writeback_batch_no?: string | null;
  storage_status: string;
  can_rollback: number;
  operator_user?: string | null;
}
export interface RollbackPreview {
  current_record_count: number;
  backup_record_count: number;
  can_rollback: boolean;
  warnings: string[];
  blocking_warnings: string[];
}

// 在线数据浏览/编辑(库表「查看数据」)
export interface TableDataColumn {
  field_name: string;   // 英文(物理列名)
  field_alias: string;  // 中文
  db_data_type: string;
  is_primary_key: number;
  is_editable: number;
  is_system_field: number;
}
export interface TableDataPage {
  columns: TableDataColumn[];
  rows: Record<string, string>[];
  total: number;
  page: number;
  page_size: number;
  allow_insert_rows: number;
  allow_delete_rows: number;
  can_edit: boolean; // effective_actions 含 'edit'
}
export interface InlineRowChange {
  pk_values: Record<string, string>;
  updates: Record<string, string | null>;
}

// 导入修订(上传平台模板→校验→差异→回写)
export interface ImportUploadResult {
  task_id: number;
  validation_status: string; // success / partial / failed
  total: number;
  passed: number;
  failed: number;
  diff_count: number;  // 修改行数
  new_count: number;   // 新增行数
  errors: any[];
}
export interface ImportDiffRow {
  row_num: number;
  pk_key: string;
  field_name: string;
  field_alias: string;
  old_value: string | null;
  new_value: string | null;
  change_type: string; // update / insert
}
export interface ImportDiff {
  diff_count: number;
  new_count: number;
  diff_rows: ImportDiffRow[];
  new_rows: Record<string, any>[];
  errors: any[];
}

// 批量导入(上传 zip/xlsx → 匹配库表 → 逐表导入+回写)
export interface BatchImportTable {
  table_config_id: number | null;
  table_name: string;
  table_alias: string;
  source_name: string; // 文件/sheet 名
  row_count: number;
  status: string;      // matched / unmatched / error
  message?: string;
}
export interface BatchImportValidate {
  batch_import_id: string;
  file_type: string;
  status: string;
  tables: BatchImportTable[];
}
export interface BatchImportConfirmResult {
  table_config_id: number;
  table_name: string;
  status: string;       // success / partial / error
  diff_count: number;
  import_task_id?: number;
  message?: string;
}

// ── 日志管理(日志中心,后端 /api/logs/*) ──
export interface LogPage<T> { total: number; items: T[]; }

export interface SystemLogItem {
  id: number;
  operation_module: string;
  operation_type: string;
  target_id?: number | null;
  target_code?: string | null;
  target_name?: string | null;
  operation_status: string;        // success / failed / ...
  operation_message?: string | null;
  request_method?: string | null;
  request_path?: string | null;
  operator_user: string;
  operator_ip?: string | null;
  created_at: string | null;
}

export interface WritebackLogItem {
  id: number;
  writeback_batch_no?: string | null;
  datasource_name?: string | null;
  table_name?: string | null;
  table_alias?: string | null;
  backup_version_no?: number | string | null;
  total_row_count?: number;
  success_row_count?: number;
  failed_row_count?: number;
  inserted_row_count?: number;
  updated_row_count?: number;
  deleted_row_count?: number;
  writeback_status: string;
  writeback_message?: string | null;
  operator_user?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
}

export interface SchedulerLogItem {
  id: number;
  task_id?: number | null;
  task_name: string;
  task_type?: string | null;
  status: string;
  result_summary?: string | null;
  error_message?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface LogQuery {
  project_id?: number;
  operation_module?: string;
  operation_type?: string;
  target_name?: string;
  operator_user?: string;
  operation_status?: string;
  writeback_status?: string;
  table_name?: string;
  task_name?: string;
  task_type?: string;
  status?: string;
  start_time?: string;
  end_time?: string;
  page?: number;
  page_size?: number;
}

export interface ExportLogItem {
  id: number;
  export_batch_no?: string | null;
  datasource_name?: string | null;
  table_name?: string | null;
  table_alias?: string | null;
  export_type?: string | null;
  row_count?: number;
  field_count?: number;
  template_version?: string | null;
  file_name?: string | null;
  operator_user?: string | null;
  remark?: string | null;
  created_at?: string | null;
}

export interface ImportLogItem {
  id: number;
  import_batch_no?: string | null;
  datasource_name?: string | null;
  table_name?: string | null;
  table_alias?: string | null;
  import_file_name?: string | null;
  total_row_count?: number;
  passed_row_count?: number;
  warning_row_count?: number;
  failed_row_count?: number;
  diff_row_count?: number;
  validation_status?: string | null;
  validation_message?: string | null;
  import_status?: string | null;
  operator_user?: string | null;
  created_at?: string | null;
}

export interface FieldChangeItem {
  id: number;
  writeback_log_id: number;
  row_pk_value?: string | null;
  field_name?: string | null;
  old_value?: string | null;
  new_value?: string | null;
  change_type?: string | null;
  created_at?: string | null;
}
