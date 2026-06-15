import { api } from './request';

export interface DashboardStats {
  datasource_count: number;
  table_count: number;
  today_export: number;
  today_import: number;
  today_writeback: number;
  structure_abnormal: number;
}

export interface RecentOperation {
  id: number;
  operation_type: string;
  operation_module: string;
  target_name: string | null;
  table_alias: string | null;
  operation_status: string;
  operation_message: string | null;
  readable_desc: string | null;
  operator_user: string;
  created_at: string | null;
}

export interface Alert {
  type: string;
  level: string;
  title: string;
  message: string;
  target_id: number;
  table_config_id?: number;
  target_name: string;
  created_at: string | null;
}

export interface TrendDay {
  date: string;
  export: number;
  import: number;
  writeback: number;
}

export interface DatasourceHealth {
  id: number;
  name: string;
  code: string;
  db_type: string;
  status: 'ok' | 'error' | 'untested';
  last_test_status: string | null;
  last_test_message: string | null;
  last_test_at: string | null;
}

export interface TopTable {
  table_config_id: number;
  table_name: string;
  datasource_name: string | null;
  op_count: number;
}

export interface TopField {
  field: string;
  count: number;
}

// Global project-context scope; appended to every dashboard query so the
// dashboard reflects the selected project/folder (backend defaults when absent).
export interface DashboardScope {
  project_id?: number;
  folder_id?: number;
}

const scopeParams = (scope?: DashboardScope) => ({
  ...(scope?.project_id != null ? { project_id: scope.project_id } : {}),
  ...(scope?.folder_id != null ? { folder_id: scope.folder_id } : {}),
});

export const getDashboardStats = (scope?: DashboardScope) =>
  api.get<DashboardStats>('/dashboard/stats', { params: scopeParams(scope) });

export const getRecentOperations = (scope?: DashboardScope) =>
  api.get<RecentOperation[]>('/dashboard/recent-operations', { params: scopeParams(scope) });

export const getAlerts = (scope?: DashboardScope) =>
  api.get<Alert[]>('/dashboard/alerts', { params: scopeParams(scope) });

export const getDashboardTrends = (days?: number, scope?: DashboardScope) =>
  api.get<TrendDay[]>('/dashboard/trends', { params: { ...(days ? { days } : {}), ...scopeParams(scope) } });

export const getDatasourceHealth = (scope?: DashboardScope) =>
  api.get<DatasourceHealth[]>('/dashboard/datasource-health', { params: scopeParams(scope) });

export const getTopTables = (days?: number, limit?: number, scope?: DashboardScope) =>
  api.get<TopTable[]>('/dashboard/top-tables', { params: { ...(days ? { days } : {}), ...(limit ? { limit } : {}), ...scopeParams(scope) } });

export const getTopFields = (days?: number, limit?: number, scope?: DashboardScope) =>
  api.get<TopField[]>('/dashboard/top-fields', { params: { ...(days ? { days } : {}), ...(limit ? { limit } : {}), ...scopeParams(scope) } });
