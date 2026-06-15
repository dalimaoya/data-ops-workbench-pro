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

export interface ProjectFormCreatePayload {
  project_id?: number;
  folder_id?: number;
  table_config_id: number;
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
