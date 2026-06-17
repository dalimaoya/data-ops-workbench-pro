import { api } from './request';

export interface ProjectFormItem {
  id: number;
  project_id: number;
  folder_id?: number | null;
  table_config_id: number;
  table_name?: string | null;
  table_alias?: string | null;
  form_code: string;
  form_name: string;
  form_type: string;
  form_schema?: Record<string, unknown>;
  submit_mode: string;
  multi_row_enabled?: number;
  design_mode?: string;
  /** P-C2 ④: merged-header bands for the ledger grid (only on single-form fetch). */
  header_groups?: { label: string; span: number }[];
  status: string;
  remark?: string | null;
  effective_actions?: string[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface FormTaskItem {
  id: number;
  project_id: number;
  form_id: number;
  form_name?: string | null;
  task_code: string;
  task_name: string;
  target_folder_ids: number[];
  cycle_type: string;
  due_at?: string | null;
  current_period_key?: string | null;
  current_period_label?: string | null;
  current_period_start?: string | null;
  current_period_end?: string | null;
  current_due_at?: string | null;
  current_period_overdue?: boolean;
  current_period_state?: string | null;
  current_period_policy?: string | null;
  status: string;
  submit_policy: string;
  remark?: string | null;
  submission_total?: number;
  submission_status_counts?: Record<string, number>;
  latest_submission_at?: string | null;
  effective_actions?: string[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface FormSubmissionItem {
  id: number;
  project_id: number;
  task_id: number;
  form_id: number;
  task_name?: string | null;
  form_name?: string | null;
  folder_id?: number | null;
  submission_code: string;
  submitter_user: string;
  status: string;
  data?: Record<string, unknown>;
  form_schema?: Record<string, unknown>;
  diff?: Record<string, unknown> | null;
  validation_result?: Record<string, unknown> | null;
  writeback_batch_no?: string | null;
  effective_actions?: string[];
  activity_at?: string | null;
  submission_period_key?: string | null;
  submission_period_label?: string | null;
  submission_period_start?: string | null;
  submission_period_end?: string | null;
  submission_period_due_at?: string | null;
  is_current_period_submission?: boolean;
  period_review_warning?: string | null;
  submitted_at?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  review_comment?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface FormSubmissionPeriodBucket {
  period_key: string;
  period_label: string;
  period_start?: string | null;
  period_end?: string | null;
  period_due_at?: string | null;
  total: number;
  current_count: number;
  backfill_count: number;
  status_counts?: Record<string, number>;
  latest_activity_at?: string | null;
}

export interface FormSubmissionPeriodSummary {
  total: number;
  current_period_count: number;
  backfill_count: number;
  status_counts?: Record<string, number>;
  latest_activity_at?: string | null;
  periods: FormSubmissionPeriodBucket[];
}

export interface ListResponse<T> {
  total: number;
  items: T[];
}

export interface FormSubmissionListResponse extends ListResponse<FormSubmissionItem> {
  period_summary?: FormSubmissionPeriodSummary;
}

export interface CollectionFieldPayload {
  name: string;          // physical column name (ascii)
  type: string;          // string | number | decimal | date | datetime | bool | text
  required?: boolean;
  max_length?: number;
  label?: string;        // business display name (Chinese ok)
  comment?: string;      // 口径/说明
}

export interface CollectionSpecPayload {
  datasource_id?: number;   // for storage_mode='create'
  table_name?: string;      // auto fb_collect_* if omitted
  table_alias?: string;
  table_comment?: string;
  fields: CollectionFieldPayload[];
}

export interface ProjectFormCreatePayload {
  project_id?: number;
  folder_id?: number;
  // required only for storage_mode='managed'
  table_config_id?: number;
  storage_mode?: 'managed' | 'collect' | 'create';
  collection?: CollectionSpecPayload;
  form_name: string;
  form_type?: string;
  status?: string;
  submit_mode?: string;
  remark?: string;
}

export interface FormTaskCreatePayload {
  form_id: number;
  task_name: string;
  target_folder_ids: number[];
  cycle_type?: string;
  due_at?: string | null;
  status?: string;
  submit_policy?: string;
  remark?: string;
}

export interface SubmissionCreatePayload {
  folder_id: number;
  data: Record<string, unknown>;
  submit?: boolean;
  validation_result?: Record<string, unknown>;
}

export const listProjectForms = (params?: Record<string, unknown>) =>
  api.get<ListResponse<ProjectFormItem>>('/form-fill/forms', { params });

export const createProjectForm = (data: ProjectFormCreatePayload) =>
  api.post<ProjectFormItem>('/form-fill/forms', data);

export const getProjectForm = (formId: number) =>
  api.get<ProjectFormItem>(`/form-fill/forms/${formId}`);

export const listFormTasks = (params?: Record<string, unknown>) =>
  api.get<ListResponse<FormTaskItem>>('/form-fill/tasks', { params });

export const createFormTask = (data: FormTaskCreatePayload) =>
  api.post<FormTaskItem>('/form-fill/tasks', data);

export const updateFormTaskStatus = (taskId: number, data: { status: 'running' | 'closed' }) =>
  api.post<FormTaskItem>(`/form-fill/tasks/${taskId}/status`, data);

export const listFormSubmissions = (params?: Record<string, unknown>) =>
  api.get<FormSubmissionListResponse>('/form-fill/submissions', { params });

export const createFormSubmission = (taskId: number, data: SubmissionCreatePayload) =>
  api.post<FormSubmissionItem>(`/form-fill/tasks/${taskId}/submissions`, data);

export const getFormSubmission = (submissionId: number) =>
  api.get<FormSubmissionItem>(`/form-fill/submissions/${submissionId}`);

export const updateFormSubmission = (submissionId: number, data: { data: Record<string, unknown>; validation_result?: Record<string, unknown> }) =>
  api.put<FormSubmissionItem>(`/form-fill/submissions/${submissionId}`, data);

export const submitFormSubmission = (submissionId: number) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/submit`);

export const copyFormSubmissionAsDraft = (submissionId: number) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/copy-as-draft`);

export const generateSubmissionWritebackPreview = (submissionId: number) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/writeback-preview`);

export const prepareSubmissionWritebackBackup = (submissionId: number) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/prepare-writeback-backup`);

export const executeSubmissionWriteback = (submissionId: number) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/execute-writeback`, { confirm: true });

export const reviewFormSubmission = (submissionId: number, data: { action: 'approve' | 'return'; comment?: string }) =>
  api.post<FormSubmissionItem>(`/form-fill/submissions/${submissionId}/review`, data);

// ── P5: multi-row / batch fill ──

export interface BatchRowItem {
  id: number;
  row_no: number;
  row_uid: string;
  row_status: string;
  row_pk_value: string | null;
  operation_type: string | null;
  data: Record<string, unknown>;
  validation_result: { valid?: boolean; errors?: Array<{ message?: string }> } | null;
  error_message: string | null;
  writeback_log_id: number | null;
}

export interface BatchItem {
  id: number;
  batch_code: string;
  status: string;
  partial_policy: string;
  form_id: number;
  folder_id: number | null;
  submitter_user: string;
  row_total: number;
  row_draft: number;
  row_submitted: number;
  row_approved: number;
  row_written_back: number;
  row_failed: number;
  writeback_batch_no: string | null;
  backup_version_no: string | null;
  validation_summary: { total?: number; invalid?: number; valid?: boolean } | null;
  submitted_at: string | null;
  rows?: BatchRowItem[];
}

export interface BatchValidateReport {
  total: number;
  invalid: number;
  valid: boolean;
  rows: Array<{
    row_no: number; row_uid: string; valid: boolean;
    // `field` is the grid column key (= field_name/field_key); null for cross-field rules.
    errors: Array<{ field?: string | null; field_name?: string; field_key?: string; field_alias?: string; message?: string }>;
  }>;
}

export interface BatchRowPayload {
  data: Record<string, unknown>;
  row_uid?: string;
  row_pk_value?: string | null;
  operation_type?: string | null;
}

export const createFormBatch = (formId: number, data: { folder_id?: number | null; task_id?: number | null; partial_policy?: string; rows: BatchRowPayload[]; submit?: boolean }) =>
  api.post<BatchItem>(`/form-fill/forms/${formId}/batches`, data);

export const listFormBatches = (formId: number, params?: Record<string, unknown>) =>
  api.get<{ items: BatchItem[] }>(`/form-fill/forms/${formId}/batches`, { params });

export const getFormBatch = (batchId: number) =>
  api.get<BatchItem>(`/form-fill/batches/${batchId}`);

export const saveBatchRows = (batchId: number, data: { rows: BatchRowPayload[]; partial_policy?: string }) =>
  api.put<BatchItem>(`/form-fill/batches/${batchId}/rows`, data);

export const validateFormBatch = (batchId: number) =>
  api.post<BatchValidateReport>(`/form-fill/batches/${batchId}/validate`);

export const submitFormBatch = (batchId: number) =>
  api.post<BatchItem>(`/form-fill/batches/${batchId}/submit`);

export const decideBatchApproval = (batchId: number, data: { action: string; comment?: string; row_decisions?: unknown }) =>
  api.post<BatchItem>(`/form-fill/batches/${batchId}/review`, data);

export const executeFormBatchWriteback = (batchId: number) =>
  api.post<BatchItem>(`/form-fill/batches/${batchId}/execute-writeback`, { confirm: true });
