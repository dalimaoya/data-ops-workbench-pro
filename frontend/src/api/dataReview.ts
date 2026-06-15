import { api } from './request';

export interface CompletionRate {
  snapshot: boolean;
  task_id: number;
  period_id: number | null;
  period_code: string;
  target_total: number;
  effective_total: number;
  completed_count: number;
  completion_rate: number | null;
  status_counts: Record<string, number>;
  folders: { folder_id: number; status: string }[];
}

export interface PeriodItem {
  period_id: number | null;
  period_code: string;
  period_label?: string;
  period_type: string;
  status: string;
  target_total: number;
  period_start: string | null;
  period_end: string | null;
  due_at: string | null;
  persisted: boolean;
}

export interface ReviewRecord {
  id: number;
  review_code: string;
  review_scope: string;
  scope_ref_id: string;
  review_type: string;
  review_status: string;
  severity: string;
  task_id: number | null;
  finding: Record<string, unknown>;
  metric: Record<string, unknown>;
  reviewer_user: string | null;
  reviewed_at: string | null;
  remark: string | null;
}

const p = (task_id: number, extra?: Record<string, unknown>) => ({ params: { task_id, ...(extra || {}) } });

export const getCompletionRate = (task_id: number, period_id?: number) =>
  api.get<CompletionRate>('/data-review/completion-rate', p(task_id, period_id ? { period_id } : {}));

export const getIntegrity = (task_id: number, period_id?: number) =>
  api.get('/data-review/integrity', p(task_id, period_id ? { period_id } : {}));

export const listPeriods = (task_id: number, status?: string) =>
  api.get<{ persisted: boolean; task_id: number; items: PeriodItem[] }>('/data-review/periods', p(task_id, status ? { status } : {}));

export const runReview = (data: { task_id: number; review_type: string; period_id?: number; folder_id?: number }) =>
  api.post('/data-review/reviews', data);

export const listReviews = (task_id: number, params?: { review_status?: string; review_type?: string }) =>
  api.get<{ task_id: number; items: ReviewRecord[] }>('/data-review/reviews', p(task_id, params));

export const resolveReview = (review_id: number, comment?: string) =>
  api.put(`/data-review/reviews/${review_id}/resolve`, { comment });

export const remindTask = (task_id: number, folder_id?: number) =>
  api.post(`/data-review/${task_id}/remind`, { folder_id });
