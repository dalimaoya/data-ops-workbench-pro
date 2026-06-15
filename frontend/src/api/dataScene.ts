import { api } from './request';

export interface DataScene {
  id: number;
  project_id?: number;
  scene_no: string;
  scene_name: string;
  datasource_id: number;
  datasource_name?: string;
  scope_type: 'all_managed' | 'selected';
  status: string;
  baseline_date?: string;
  table_count: number;
  total_row_count: number;
  snapshot_started_at?: string;
  snapshot_finished_at?: string;
  operator_user: string;
  remark?: string;
  error_message?: string;
  created_at?: string;
  updated_at?: string;
  effective_actions?: string[];
}

export interface DataSceneItem {
  id: number;
  scene_id: number;
  table_config_id: number;
  table_name: string;
  table_alias?: string;
  snapshot_table_name: string;
  scene_table_name: string;
  record_count: number;
  structure_hash?: string;
  current_structure_hash?: string;
  copy_status: string;
  error_message?: string;
  created_at?: string;
  effective_actions?: string[];
}

export interface DataSceneJob {
  id: number;
  apply_batch_no: string;
  apply_type: string;
  source_type: string;
  status: string;
  table_count: number;
  total_row_count: number;
  operator_user: string;
  started_at?: string;
  finished_at?: string;
  error_detail_json?: string;
}

export interface DataSceneDetail extends DataScene {
  items: DataSceneItem[];
  jobs: DataSceneJob[];
}

export interface CreateDataSceneRequest {
  project_id?: number;
  scene_name: string;
  datasource_id: number;
  scope_type: 'all_managed' | 'selected';
  table_config_ids: number[];
  baseline_date?: string;
  remark?: string;
}

export interface AddDataSceneTablesRequest {
  table_config_ids: number[];
}

export interface RestoreDataSceneRequest {
  source_type: 'scene' | 'snapshot';
  confirm: boolean;
  force?: boolean;
  apply_date?: string;
}

export interface RestoreDataSceneResult {
  success: boolean;
  apply_batch_no: string;
  scene_no: string;
  source_type: string;
  status?: string;
  restored_table_count: number;
  restored_row_count: number;
  writeback_batches: string[];
  pre_backups: Array<{
    table_config_id: number;
    table_name: string;
    backup_version_no: string;
    backup_table_name: string;
    record_count: number;
  }>;
  started_at: string;
  finished_at?: string;
  warnings?: string[];
}

export interface PreviewDataSceneRequest {
  source_type: 'scene' | 'snapshot';
  apply_date?: string;
}

export interface SceneRestorePreviewSample {
  field_name: string;
  field_alias?: string;
  rule_type: string;
  offset_days: number;
  old_value?: string | number | null;
  new_value?: string | number | null;
}

export interface SceneRestorePreviewItem {
  item_id: number;
  table_config_id: number;
  table_name: string;
  table_alias?: string;
  source_row_count: number;
  restore_row_count: number;
  structure_status: 'same' | 'changed' | 'missing_config';
  copy_status: string;
  date_rule_count: number;
  enabled_date_rule_count: number;
  date_rule_samples: SceneRestorePreviewSample[];
  warnings: string[];
  blocking_warnings: string[];
}

export interface SceneRestorePreview {
  scene_id: number;
  scene_no: string;
  scene_name: string;
  source_type: string;
  baseline_date?: string;
  apply_date: string;
  table_count: number;
  total_source_rows: number;
  total_restore_rows: number;
  enabled_date_rule_count: number;
  can_restore: boolean;
  requires_force: boolean;
  warnings: string[];
  blocking_warnings: string[];
  items: SceneRestorePreviewItem[];
}

export interface SceneDataColumn {
  field_name: string;
  field_alias: string;
  db_data_type: string;
  is_primary_key: number;
  is_system_field: number;
  is_editable: number;
}

export interface SceneBulkDateAdjustRequest {
  field_name: string;
  rule_type: 'shift_by_apply_date' | 'set_apply_date';
  baseline_date?: string;
  apply_date?: string;
  offset_days: number;
  preserve_time: number;
}

export interface SceneBulkDateAdjustResult {
  total_row_count: number;
  updated_row_count: number;
  skipped_row_count: number;
  field_name: string;
  rule_type: string;
  apply_date: string;
  baseline_date: string;
}

export interface SceneDataRow {
  pk_values: Record<string, string | number | null>;
  data: Record<string, string | number | null>;
}

export interface SceneDataResponse {
  scene_id: number;
  item_id: number;
  table_config_id: number;
  table_name: string;
  table_alias?: string;
  pk_fields: string[];
  columns: SceneDataColumn[];
  total: number;
  rows: SceneDataRow[];
}

export interface SceneDateRule {
  id?: number;
  scene_id?: number;
  scene_item_id: number;
  table_config_id: number;
  table_name?: string;
  table_alias?: string;
  field_name: string;
  field_alias?: string;
  db_data_type?: string;
  rule_type: 'shift_by_apply_date' | 'set_apply_date' | 'keep';
  offset_days: number;
  preserve_time: number;
  enabled: number;
  remark?: string;
}

export const listDataScenes = (params?: Record<string, unknown>) =>
  api.get<{ total: number; items: DataScene[] }>('/data-scenes', { params });

export const createDataScene = (data: CreateDataSceneRequest) =>
  api.post<DataSceneDetail>('/data-scenes', data);

export const getDataScene = (id: number) =>
  api.get<DataSceneDetail>(`/data-scenes/${id}`);

export const addDataSceneTables = (id: number, data: AddDataSceneTablesRequest) =>
  api.post<DataSceneDetail>(`/data-scenes/${id}/items`, data);

export const deleteDataSceneItem = (sceneId: number, itemId: number) =>
  api.delete<DataSceneDetail>(`/data-scenes/${sceneId}/items/${itemId}`);

export const restoreDataScene = (id: number, data: RestoreDataSceneRequest) =>
  api.post<RestoreDataSceneResult>(`/data-scenes/${id}/restore`, data);

export const previewDataScene = (id: number, data: PreviewDataSceneRequest) =>
  api.post<SceneRestorePreview>(`/data-scenes/${id}/preview`, data);

export const getSceneItemData = (sceneId: number, itemId: number, params?: Record<string, unknown>) =>
  api.get<SceneDataResponse>(`/data-scenes/${sceneId}/items/${itemId}/data`, { params });

export const updateSceneItemData = (
  sceneId: number,
  itemId: number,
  changes: Array<{ pk_values: Record<string, string | number | null>; updates: Record<string, string | number | null> }>,
) => api.put<{ updated: number }>(`/data-scenes/${sceneId}/items/${itemId}/data`, { changes });

export const bulkAdjustSceneItemDate = (
  sceneId: number,
  itemId: number,
  data: SceneBulkDateAdjustRequest,
) => api.post<SceneBulkDateAdjustResult>(`/data-scenes/${sceneId}/items/${itemId}/date-adjust`, data);

export const listSceneDateRules = (sceneId: number) =>
  api.get<{ items: SceneDateRule[] }>(`/data-scenes/${sceneId}/date-rules`);

export const suggestSceneDateRules = (sceneId: number) =>
  api.get<{ items: SceneDateRule[] }>(`/data-scenes/${sceneId}/date-rules/suggestions`);

export const saveSceneDateRules = (sceneId: number, rules: SceneDateRule[]) =>
  api.put<{ saved: number }>(`/data-scenes/${sceneId}/date-rules`, { rules });
