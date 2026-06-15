import { api } from './request';

export interface FillApproval {
  id: number;
  approval_code: string;
  approval_target: string;
  target_id: number;
  approval_type: string;
  status: string;
  task_id: number | null;
  form_id: number | null;
  folder_id: number | null;
  requested_by: string;
  request_time: string | null;
  approver_user: string | null;
  approve_time: string | null;
  decision_comment: string | null;
  row_decisions: unknown;
  submission: Record<string, unknown> | null;
}

export const listFillApprovals = (params?: Record<string, unknown>) =>
  api.get<{ items: FillApproval[] }>('/form-approval/approvals', { params });

export const decideFillApproval = (id: number, data: { action: string; comment?: string }) =>
  api.post(`/form-approval/approvals/${id}/decide`, data);
