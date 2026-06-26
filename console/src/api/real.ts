// 真实后端实现(逐函数替换 mock)。形状映射:后端响应 → console 类型。
import { client } from './client';
import { activeToSchema, fieldsFromFormSchema, type FormSchema } from '../pages/filling/designer/formSchema';
import type { Department, DepartmentInput, UserLite, ApprovalFlow, ApprovalFlowInput } from './types';
import type { RoleItem, RoleActionOption, RoleCreateInput, RoleUpdateInput } from './types';
import type { UserAccountItem, UserCreateInput, UserUpdateInput } from './types';
import type { LdapConfigData, OAuthConfigData } from './types';
import type { ApprovalOverview, ApprovalInstanceItem, ApprovalTaskItem } from './types';
import type { AiConfig, AiConfigUpdate, AiTestRequest, AiTestResult } from './types';
import type { ProjectMemoryItem, ProjectMemoryInput } from './types';
import type { NotificationPage, NotifyChannel, NotifySubscriptionData, NotifyLogItem } from './types';
import type { PlatformBackupItem } from './types';
import type { MaskFieldConfig, BatchTableResult, ParsedImportTable } from './types';
import type { SmartFillFieldDef, SmartFillResult, ValidateResult, FieldSuggestResult, AiValidateConfig, AiCleaningRules, PredictResult } from './types';
import type {
  Project, DashboardStats, Datasource, DatasourceInput, FormItem,
  ManagedTable, FieldConfig, FolderNode, BackupVersion, RollbackPreview, StructureDiff,
  SubmissionItem, SubmissionDetail, SubmissionField,
  DesignField, DesignFieldInput, DesignValidationInput,
  RemoteTable, OnboardTableInput,
  TaskItem, TaskInput, TaskProgress, DeptProgress, DeptFillStatus,
  TableDataPage, InlineRowChange, ImportUploadResult, ImportDiff,
  BatchImportValidate, BatchImportConfirmResult,
  BatchItem, BatchDetail, CapabilityItem,
} from './types';

// 后端 last_test_status 用 'failed';console 类型用 'fail'。
function normTestStatus(v: any): Datasource['last_test_status'] {
  if (v === 'success') return 'success';
  if (v === 'failed' || v === 'fail') return 'fail';
  return undefined;
}

export async function fetchProjects(): Promise<Project[]> {
  const [list, def] = await Promise.all([
    client.get('/projects'),
    client.get('/projects/default').catch(() => ({ data: null })),
  ]);
  const defaultId = def.data?.id;
  const items = list.data?.items ?? [];
  return items.map((p: any) => ({
    id: p.id,
    project_code: p.project_code,
    project_name: p.project_name,
    project_type: p.project_type,
    status: p.status,
    owner_user: p.owner_user,
    is_default: p.id === defaultId,
    remark: p.remark ?? undefined,
  }));
}

function mapProject(p: any): Project {
  return {
    id: p.id, project_code: p.project_code, project_name: p.project_name,
    project_type: p.project_type, status: p.status, owner_user: p.owner_user,
    remark: p.remark ?? undefined,
  };
}

// 新建项目(管理员):后端自动生成 project_code + 默认根目录。
export async function createProject(body: { project_name: string; project_type?: string; remark?: string }): Promise<Project> {
  const res = await client.post('/projects', body);
  return mapProject(res.data);
}

// 改项目名/备注/状态(管理员)。
export async function updateProject(id: number, body: { project_name?: string; remark?: string; status?: string }): Promise<Project> {
  const res = await client.put(`/projects/${id}`, body);
  return mapProject(res.data);
}

// Capability 能力开关:前端 Provider 启动拉取 key→enabled 投影(吸收自 smart-data-platform)。
export async function fetchCapabilityStatus(): Promise<Record<string, boolean>> {
  const res = await client.get('/capability/status');
  return res.data ?? {};
}

// 管理页:全集 meta + 状态(admin);切换(superadmin)。
export async function fetchCapabilityList(): Promise<CapabilityItem[]> {
  const res = await client.get('/capability/all');
  return res.data ?? [];
}
export async function setCapability(capKey: string, enabled: boolean, note?: string): Promise<CapabilityItem> {
  const res = await client.patch(`/capability/${capKey}`, { enabled, note });
  return res.data;
}

// 角色管理(P1 角色可管理化)
export async function fetchRoles(): Promise<RoleItem[]> {
  const res = await client.get('/roles');
  return res.data ?? [];
}
export async function fetchRoleActions(): Promise<RoleActionOption[]> {
  const res = await client.get('/roles/actions');
  return res.data ?? [];
}
export async function createRole(body: RoleCreateInput): Promise<RoleItem> {
  const res = await client.post('/roles', body);
  return res.data;
}
export async function updateRole(roleKey: string, patch: RoleUpdateInput): Promise<RoleItem> {
  const res = await client.put(`/roles/${roleKey}`, patch);
  return res.data;
}
export async function deleteRole(roleKey: string): Promise<{ detail: string }> {
  const res = await client.delete(`/roles/${roleKey}`);
  return res.data;
}

// 用户管理(后端 users.py;require_role admin)
export async function fetchUserList(): Promise<UserAccountItem[]> {
  const res = await client.get('/users');
  return res.data ?? [];
}
export async function createUser(body: UserCreateInput): Promise<UserAccountItem> {
  const res = await client.post('/users', body);
  return res.data;
}
export async function updateUser(id: number, patch: UserUpdateInput): Promise<UserAccountItem> {
  const res = await client.put(`/users/${id}`, patch);
  return res.data;
}
export async function setUserStatus(id: number, status: string): Promise<{ detail: string }> {
  const res = await client.put(`/users/${id}/status`, { status });
  return res.data;
}
export async function resetUserPassword(id: number, newPassword: string): Promise<{ detail: string }> {
  const res = await client.put(`/users/${id}/reset-password`, { new_password: newPassword });
  return res.data;
}
export async function forceLogoutUser(id: number): Promise<{ detail: string }> {
  const res = await client.post(`/users/${id}/force-logout`);
  return res.data;
}

// 认证/身份源配置(超管)
export async function fetchLdapConfig(): Promise<LdapConfigData> {
  const res = await client.get('/auth/config/ldap');
  return res.data;
}
export async function saveLdapConfig(body: LdapConfigData): Promise<LdapConfigData> {
  const res = await client.put('/auth/config/ldap', body);
  return res.data;
}
export async function fetchOAuthConfigs(): Promise<OAuthConfigData[]> {
  const res = await client.get('/auth/config/oauth');
  return res.data ?? [];
}
export async function saveOAuthConfig(provider: string, body: OAuthConfigData): Promise<OAuthConfigData> {
  const res = await client.put(`/auth/config/oauth/${provider}`, body);
  return res.data;
}
export async function deleteOAuthConfig(provider: string): Promise<{ detail: string }> {
  const res = await client.delete(`/auth/config/oauth/${provider}`);
  return res.data;
}

// 智能配置(AI):引擎模式(离线规则/联网API/本地模型)+ 功能开关。对接现成后端 /api/ai/*(零后端改)。
export async function fetchAiConfig(): Promise<AiConfig> {
  const res = await client.get('/ai/config');
  return res.data;
}
export async function updateAiConfig(body: AiConfigUpdate): Promise<AiConfig> {
  const res = await client.put('/ai/config', body);
  return res.data;
}
export async function testAiConnection(body: AiTestRequest): Promise<AiTestResult> {
  const res = await client.post('/ai/config/test', body);
  return res.data;
}

// 项目记忆 / AI 背景:接现成 /api/project-memory(零后端改)。
export async function fetchProjectMemory(params: {
  project_id?: number | null; memory_type?: string; status?: string; keyword?: string; page?: number; page_size?: number;
}): Promise<{ total: number; items: ProjectMemoryItem[] }> {
  const res = await client.get('/project-memory', { params });
  return res.data;
}
export async function createProjectMemory(body: ProjectMemoryInput): Promise<ProjectMemoryItem> {
  const res = await client.post('/project-memory', body);
  return res.data;
}
export async function upsertProjectMemory(body: ProjectMemoryInput): Promise<{ item: ProjectMemoryItem; created: boolean; action: string }> {
  const res = await client.post('/project-memory/upsert', body);
  return res.data;
}
export async function updateProjectMemory(id: number, body: Partial<ProjectMemoryInput>): Promise<ProjectMemoryItem> {
  const res = await client.put(`/project-memory/${id}`, body);
  return res.data;
}
export async function deleteProjectMemory(id: number): Promise<void> {
  await client.delete(`/project-memory/${id}`);
}

// 站内通知:接现成 /api/notifications(零后端改)。
export async function fetchNotifications(params: { unread?: boolean; page?: number; page_size?: number } = {}): Promise<NotificationPage> {
  const res = await client.get('/notifications', { params });
  return res.data;
}
export async function markNotificationRead(id: number): Promise<void> {
  await client.put(`/notifications/${id}/read`);
}
export async function markAllNotificationsRead(): Promise<void> {
  await client.put('/notifications/read-all');
}

// 外部多渠道推送:接现成 /api/notification-push(零后端改)。
export async function fetchNotifyChannels(): Promise<NotifyChannel[]> {
  const r = await client.get('/notification-push/channels');
  return r.data?.items ?? [];
}
export async function createNotifyChannel(body: { channel_type: string; name: string; config: Record<string, any>; enabled: boolean }): Promise<void> {
  await client.post('/notification-push/channels', body);
}
export async function updateNotifyChannel(id: number, body: { name?: string; config?: Record<string, any>; enabled?: boolean }): Promise<void> {
  await client.put(`/notification-push/channels/${id}`, body);
}
export async function deleteNotifyChannel(id: number): Promise<void> {
  await client.delete(`/notification-push/channels/${id}`);
}
export async function testNotifyChannel(id: number, message?: string): Promise<{ success: boolean; detail?: string }> {
  const r = await client.post(`/notification-push/channels/${id}/test`, { message: message ?? '这是一条测试消息 / test' });
  return r.data;
}
export async function fetchNotifySubscriptions(): Promise<NotifySubscriptionData> {
  const r = await client.get('/notification-push/subscriptions');
  return r.data;
}
export async function saveNotifySubscriptions(subscriptions: Record<string, string[]>): Promise<void> {
  await client.put('/notification-push/subscriptions', { subscriptions });
}
export async function fetchNotifyLogs(limit = 50): Promise<NotifyLogItem[]> {
  const r = await client.get('/notification-push/logs', { params: { limit } });
  return r.data?.items ?? [];
}

// 数据脱敏:字段脱敏规则配置 + 脱敏导出(独立明文 xlsx,仅供外送/报送,不可回导)。
export async function fetchMaskConfig(tableId: number): Promise<MaskFieldConfig[]> {
  const r = await client.get(`/data-maintenance/${tableId}/mask-config`);
  return r.data?.fields ?? [];
}
export async function updateMaskConfig(
  tableId: number,
  rules: { field_name: string; rule_type: string; custom_pattern?: string | null; custom_replace?: string | null }[],
): Promise<void> {
  await client.put(`/data-maintenance/${tableId}/mask-config`, { rules });
}
// 多表纳管 AI 推荐:采样 + 规则/记忆/LLM 推断 表中文名 + 字段中文名 + 主键/系统字段。
export async function batchManageTables(body: {
  project_id?: number | null; folder_id?: number | null; datasource_id: number;
  db_name?: string; table_names: string[]; auto_ai_suggest?: boolean; sample_count?: number;
}): Promise<BatchTableResult[]> {
  const r = await client.post('/batch-manage/tables', { auto_ai_suggest: true, ...body });
  return r.data?.data?.results ?? [];
}
// 批量确认纳管:一次写多张 TableConfig + FieldConfig(含 AI 字段中文名),替代逐表往返。
export async function batchConfirm(body: {
  project_id?: number | null; folder_id?: number | null; datasource_id: number; db_name?: string; tables: any[];
}): Promise<{ created_tables?: any[]; errors?: any[] }> {
  const r = await client.post('/batch-manage/confirm', body);
  return r.data;
}

// 平台备份/恢复。整库逻辑导出/迁移/灾备(接现成 /api/platform/*)。
export async function fetchBackupHistory(): Promise<PlatformBackupItem[]> {
  const r = await client.get('/platform/backup/history');
  return r.data?.data ?? [];
}
export async function createBackup(body: { include_logs?: boolean; include_backups?: boolean }): Promise<any> {
  const r = await client.post('/platform/backup', { format: 'zip', ...body });
  return r.data;
}
export async function deleteBackup(filename: string): Promise<void> {
  await client.delete(`/platform/backup/${encodeURIComponent(filename)}`);
}
export async function uploadBackup(file: File): Promise<any> {
  const fd = new FormData();
  fd.append('file', file);
  const r = await client.post('/platform/backup/upload', fd);
  return r.data;
}
export async function restoreBackup(body: { backup_file: string; mode: string; confirm: boolean }): Promise<any> {
  const r = await client.post('/platform/restore', body);
  return r.data;
}

// 智能导入:解析上传文档抽取表格(填报批量上传用 full=true 取全部行)。
export async function parseImportFile(file: File, full = true): Promise<ParsedImportTable[]> {
  const fd = new FormData();
  fd.append('file', file);
  const r = await client.post('/ai/import/parse-file', fd, { params: { full } });
  return r.data?.data?.tables ?? [];
}

// 单表结构检测(巡检融入数据管理):对比远端结构与基线,回写 structure_check_status。
export async function checkTableStructure(tableId: number, rebaseline = false): Promise<{ status: string; message: string; field_count: number }> {
  const r = await client.post(`/health-check/table/${tableId}`, null, { params: { rebaseline } });
  return r.data;
}

export async function exportMasked(tableId: number): Promise<{ blob: Blob; filename: string }> {
  const res = await client.post(`/data-maintenance/${tableId}/export-masked`, null, { responseType: 'blob' });
  const cd = (res.headers['content-disposition'] || '') as string;
  const m = /filename\*?=(?:UTF-8'')?["']?([^"';]+)/i.exec(cd);
  return { blob: res.data, filename: m ? decodeURIComponent(m[1]) : `masked_${tableId}.xlsx` };
}

// 填报智能填报:把当前台账行 + 字段定义发给后端规则引擎,拿回空白单元格建议(不写库)。
export async function fillingSmartFill(body: {
  fields: SmartFillFieldDef[];
  rows: Record<string, any>[];
  target_keys?: string[];
}): Promise<SmartFillResult> {
  const res = await client.post('/filling/ai/smart-fill', body);
  return res.data;
}

// 填报智能校验:把待提交行 + 历史基线发给后端规则引擎,拿回离群/格式/重复/跨字段告警(不阻断)。
export async function fillingValidate(body: {
  fields: SmartFillFieldDef[];
  submit_rows: { idx: number; data: Record<string, any> }[];
  history_rows: Record<string, any>[];
  checks?: string[];
}): Promise<ValidateResult> {
  const res = await client.post('/filling/ai/validate', body);
  return res.data;
}

// 表单设计器:按字段标识推断中文名 + 枚举候选(项目专属记忆优先于通用规则,无 LLM)。
export async function fillingSuggestField(name: string, projectId?: number | null): Promise<FieldSuggestResult> {
  const res = await client.post('/filling/ai/suggest-field', { name, project_id: projectId ?? undefined });
  return res.data;
}

// 填报 AI 预测下期:把台账历史交给模型预测下一期一行(需联网/本地模型);带 project_id 注入项目背景。
export async function fillingPredict(body: {
  fields: SmartFillFieldDef[];
  history_rows: Record<string, any>[];
  project_id?: number | null;
}): Promise<PredictResult> {
  const res = await client.post('/filling/ai/predict', body);
  return res.data;
}

// 智能校验配置 + 导入清洗规则(智能配置页用,对接现成后端)。
export async function fetchAiValidateConfig(): Promise<AiValidateConfig> {
  const res = await client.get('/ai/validate-config');
  return res.data;
}
export async function updateAiValidateConfig(body: Partial<AiValidateConfig>): Promise<AiValidateConfig> {
  const res = await client.put('/ai/validate-config', body);
  return res.data;
}
export async function fetchAiCleaningRules(): Promise<AiCleaningRules> {
  const res = await client.get('/ai/cleaning-rules');
  return res.data;
}
export async function updateAiCleaningRules(body: Partial<AiCleaningRules>): Promise<AiCleaningRules> {
  const res = await client.put('/ai/cleaning-rules', body);
  return res.data;
}

export async function fetchDashboard(projectId: number): Promise<DashboardStats> {
  const [stats, forms, tasks] = await Promise.all([
    client.get('/dashboard/stats', { params: { project_id: projectId } }),
    client.get('/form-fill/forms', { params: { project_id: projectId } }).catch(() => ({ data: { items: [] } })),
    client.get('/form-fill/tasks', { params: { project_id: projectId } }).catch(() => ({ data: { items: [] } })),
  ]);
  const s = stats.data ?? {};
  return {
    datasource_count: s.datasource_count ?? 0,
    table_count: s.table_count ?? 0,
    form_count: (forms.data?.items ?? []).length,
    task_count: (tasks.data?.items ?? []).length,
    structure_abnormal: s.structure_abnormal ?? 0,
    today_export: s.today_export ?? 0,
    today_import: s.today_import ?? 0,
    today_writeback: s.today_writeback ?? 0,
  };
}

export async function fetchDatasources(projectId: number): Promise<Datasource[]> {
  const [list, online] = await Promise.all([
    client.get('/datasource', { params: { project_id: projectId, page_size: 100 } }),
    client.get('/datasource/online-status', { params: { project_id: projectId } }).catch(() => ({ data: { status: {} } })),
  ]);
  const st: Record<string, boolean> = online.data?.status ?? {};
  const rows = Array.isArray(list.data) ? list.data : (list.data?.items ?? []);
  return rows.map((d: any) => ({
    id: d.id,
    datasource_name: d.datasource_name,
    db_type: d.db_type,
    host: d.host,
    port: d.port,
    database_name: d.database_name,
    status: d.status,
    online: st[String(d.id)],
    managed_count: d.managed_count ?? 0,
    last_test_status: normTestStatus(d.last_test_status),
    last_test_at: d.last_test_at ?? undefined,
    ssh_enabled: d.ssh_enabled ?? 0,
    ssh_host: d.ssh_host ?? null,
    ssh_port: d.ssh_port ?? null,
    ssh_username: d.ssh_username ?? null,
  }));
}

// create/update 返回 DatasourceOut(无 managed_count/online)。
function mapDatasource(d: any): Datasource {
  return {
    id: d.id,
    datasource_name: d.datasource_name,
    db_type: d.db_type,
    host: d.host ?? '',
    port: d.port ?? 0,
    database_name: d.database_name ?? '',
    status: d.status,
    online: d.online,
    managed_count: d.managed_count ?? 0,
    last_test_status: normTestStatus(d.last_test_status),
    last_test_at: d.last_test_at ?? undefined,
    ssh_enabled: d.ssh_enabled ?? 0,
    ssh_host: d.ssh_host ?? null,
    ssh_port: d.ssh_port ?? null,
    ssh_username: d.ssh_username ?? null,
  };
}

export async function createDatasource(projectId: number, body: DatasourceInput): Promise<Datasource> {
  const res = await client.post('/datasource', { project_id: projectId, ...body });
  return mapDatasource(res.data);
}

export async function updateDatasource(id: number, body: DatasourceInput): Promise<Datasource> {
  // password 留空时不下发,避免覆盖原密码。
  const payload: Record<string, any> = { ...body };
  if (!payload.password) delete payload.password;
  if (!payload.ssh_password) delete payload.ssh_password;       // 留空=不改
  if (!payload.ssh_private_key) delete payload.ssh_private_key;
  const res = await client.put(`/datasource/${id}`, payload);
  return mapDatasource(res.data);
}

export async function deleteDatasource(id: number, cascade = false): Promise<{ deleted_tables: number }> {
  const res = await client.delete(`/datasource/${id}`, { params: { cascade } });
  return { deleted_tables: res.data?.deleted_tables ?? 0 };
}

// 保存前测连接(用表单里的明文配置)。
export async function testDatasourceConnection(body: DatasourceInput): Promise<{ success: boolean; message: string }> {
  const res = await client.post('/datasource/test-connection', {
    db_type: body.db_type,
    host: body.host ?? '',
    port: body.port ?? 0,
    database_name: body.database_name,
    schema_name: body.schema_name,
    username: body.username ?? '',
    password: body.password ?? '',
    ssh_enabled: body.ssh_enabled ?? 0,
    ssh_host: body.ssh_host,
    ssh_port: body.ssh_port,
    ssh_username: body.ssh_username,
    ssh_password: body.ssh_password,
    ssh_private_key: body.ssh_private_key,
  });
  return res.data;
}

// 测已存在的数据源(用库里加密的密码),并落 last_test_*。
export async function testExistingDatasource(id: number): Promise<{ success: boolean; message: string }> {
  const res = await client.post(`/datasource/${id}/test`);
  return res.data;
}

export async function fetchManagedCount(id: number): Promise<number> {
  const res = await client.get(`/datasource/${id}/managed-count`);
  return res.data?.count ?? 0;
}

// ── 表单设计器 ─────────────────────────────────────────────────────────
// 一个表单可能处于 schema 模式(form_schema)或 designer 模式(已激活版本)。
// /form-design/forms/{id}/active 给:designer 字段 + available_columns(可加的物理列名,is_displayed=1)。

async function loadDesignContext(formId: number) {
  const [formRes, activeRes] = await Promise.all([
    client.get(`/form-fill/forms/${formId}`),
    client.get(`/form-design/forms/${formId}/active`),
  ]);
  const form = formRes.data ?? {};
  const active = activeRes.data ?? {};
  let tableFields: any[] = [];
  if (form.table_config_id) {
    const r = await client.get(`/field-config/${form.table_config_id}`);
    tableFields = Array.isArray(r.data) ? r.data : (r.data?.items ?? []);
  }
  const fieldMap: Record<string, any> = {};
  tableFields.forEach((f) => { fieldMap[f.field_name] = f; });
  return { form, active, fieldMap };
}

// 当前表单"用到"的物理列:designer 用 db_mapping_field;schema 模式用 form_schema 的 field_name。
function usedColumns(form: any, active: any): Set<string> {
  const designerFields: any[] = active?.fields ?? [];
  const names = designerFields.length
    ? designerFields.map((d) => d.db_mapping_field)
    : (form?.form_schema?.fields ?? []).map((f: any) => f.field_name);
  return new Set<string>(names.filter(Boolean));
}

export async function fetchFormDesign(formId: number): Promise<DesignField[]> {
  const { form, active, fieldMap } = await loadDesignContext(formId);
  const designerFields: any[] = active?.fields ?? [];
  if (designerFields.length) {
    return designerFields.map((d) => {
      const col = fieldMap[d.db_mapping_field] ?? {};
      return {
        field_key: d.field_key,
        label: d.label ?? d.field_key,
        db_type: col.db_data_type ?? d.field_type ?? 'text',
        is_pk: col.is_primary_key ? 1 : 0,
        is_required: d.is_required ? 1 : 0,
        is_readonly: d.is_readonly ? 1 : 0,
        is_visible: d.is_visible === false ? 0 : 1,
      };
    });
  }
  // schema 模式:当前字段来自 form_schema(= build_form_schema_from_table)
  const schemaFields: any[] = form?.form_schema?.fields ?? [];
  return schemaFields.map((f) => ({
    field_key: f.field_name,
    label: f.field_alias ?? f.field_name,
    db_type: f.db_data_type ?? 'text',
    is_pk: f.primary_key ? 1 : 0,
    is_required: f.required ? 1 : 0,
    is_readonly: f.editable === false ? 1 : 0,
    is_visible: 1,
  }));
}

export async function fetchAvailableColumns(formId: number): Promise<{ field_key: string; label: string; db_type: string }[]> {
  const { form, active, fieldMap } = await loadDesignContext(formId);
  const knownNames: string[] = active?.available_columns ?? [];  // 后端权威:可显示的物理列名
  const used = usedColumns(form, active);
  return knownNames
    .filter((name) => !used.has(name))
    .map((name) => {
      const col = fieldMap[name] ?? {};
      return { field_key: name, label: col.field_alias ?? name, db_type: col.db_data_type ?? 'text' };
    });
}

// 保存并发布:建一个设计版本(字段 + 校验规则)→ 激活(表单切 designer 模式)。
// console 的 field_key 即物理列名,故 db_mapping_field = field_key。
export async function saveFormDesign(
  formId: number,
  body: { fields: DesignFieldInput[]; validations: DesignValidationInput[]; design?: object },
): Promise<{ version_no: number }> {
  const fields = body.fields.map((f, idx) => ({
    field_key: f.field_key,
    label: f.label || f.field_key,
    field_type: f.field_type || 'string',
    db_mapping_field: f.field_key,
    enum_values: f.enum_values && f.enum_values.length ? f.enum_values : undefined,
    display_order: idx,
    is_required: f.is_required,
    is_readonly: f.is_readonly,
    is_visible: f.is_visible,
  }));
  const validations = body.validations.map((v) => ({
    field_key: v.field_key, rule_type: v.rule_type, config: v.config,
  }));
  const createRes = await client.post(`/form-design/forms/${formId}/versions`, { fields, validations, design: body.design ?? {} });
  const versionId = createRes.data?.id;
  const actRes = await client.post(`/form-design/versions/${versionId}/activate`);
  return { version_no: actRes.data?.version_no };
}

// 富 schema 读回(自研设计器用):loadDesignContext 已取齐 active + fieldMap,这里只把它适配成 FormSchema。
// 不复用 fetchFormDesign —— 它拍平成 DesignField[],丢了 active.design(widget blob)和列元数据。
export async function fetchFormSchema(formId: number): Promise<FormSchema> {
  const { form, active, fieldMap } = await loadDesignContext(formId);
  const s = activeToSchema(active, fieldMap);
  if (s.fields.length) return s;
  // schema 模式(无设计器版本):用 form_schema 预填,让设计器编辑现有表单而非空白。
  return { version: 1, fields: fieldsFromFormSchema(form?.form_schema) };
}

// ── 纳管向导 ───────────────────────────────────────────────────────────
// 数据源未必设了默认库(ds.database_name 可能为空),故纳管前先让用户选库。

export async function fetchDatabases(dsId: number): Promise<string[]> {
  const res = await client.get(`/datasource/${dsId}/databases`);
  return res.data?.databases ?? [];
}

// 远端物理表清单。后端不返回 is_managed/row_count,故 is_managed 由已纳管表名比对得出。
export async function fetchRemoteTables(dsId: number, dbName?: string): Promise<RemoteTable[]> {
  const [remoteRes, managedRes] = await Promise.all([
    client.get(`/table-config/remote-tables/${dsId}`, { params: { db_name: dbName } }),
    client.get('/table-config', { params: { datasource_id: dsId, db_name: dbName, page_size: 500 } }),
  ]);
  const managedRows = Array.isArray(managedRes.data) ? managedRes.data : (managedRes.data?.items ?? []);
  const managed = new Set<string>(managedRows.map((t: any) => t.table_name));
  const tables = remoteRes.data?.tables ?? [];
  return tables.map((t: any) => ({
    table_name: t.table_name,
    table_comment: t.table_comment ?? '',
    row_count: t.row_count ?? 0,
    is_managed: managed.has(t.table_name),
  }));
}

// 逐表纳管:remote-preview 反查主键(后端 create 要求 primary_key_fields 非空)→ POST /table-config(自动拉字段)。
export async function onboardTables(
  dsId: number,
  dbName: string | undefined,
  folderId: number | null,
  tables: OnboardTableInput[],
): Promise<ManagedTable[]> {
  const created: ManagedTable[] = [];
  for (const t of tables) {
    const prev = await client.get(`/table-config/remote-preview/${dsId}`, {
      params: { table_name: t.table_name, db_name: dbName },
    });
    const cols: any[] = prev.data?.columns ?? [];
    const pk = cols.filter((c) => c.is_primary_key).map((c) => c.column_name);
    const primary_key_fields = pk.length ? pk.join(',') : (cols[0]?.column_name ?? 'id');
    const res = await client.post('/table-config', {
      datasource_id: dsId,
      db_name: dbName,
      table_name: t.table_name,
      table_alias: t.table_alias,
      table_comment: t.table_comment,
      primary_key_fields,
      folder_id: folderId ?? undefined,
    });
    created.push(mapTable(res.data));
  }
  return created;
}

// ── 任务(列表/进度/新建)──────────────────────────────────────────────
// 后端 FormFillTask 是单表单;前端「一个任务多张表」靠拆成 N 条 task(同名),
// 列表再按 task_name 聚合回一行(form_ids/form_names/task_ids 合并)。

const DONE_STATUSES = new Set(['approved', 'written_back']);

export async function fetchTasks(projectId: number): Promise<TaskItem[]> {
  const [tasksRes, folders] = await Promise.all([
    client.get('/form-fill/tasks', { params: { project_id: projectId } }),
    fetchFolders(projectId),
  ]);
  const nameById = new Map<number, string>(folders.map((f) => [f.id, f.folder_name]));
  const rows: any[] = tasksRes.data?.items ?? [];
  const groups = new Map<string, any[]>();
  for (const t of rows) groups.set(t.task_name, [...(groups.get(t.task_name) ?? []), t]);

  const items: TaskItem[] = [];
  for (const [name, gtasks] of groups) {
    const first = gtasks[0];
    const folderIds = new Set<number>();
    let completed = 0, target = 0;
    gtasks.forEach((t) => {
      (t.target_folder_ids ?? []).forEach((id: number) => folderIds.add(id));
      const sc = t.submission_status_counts ?? {};
      completed += (sc.approved ?? 0) + (sc.written_back ?? 0);
      target += (t.target_folder_ids ?? []).length;
    });
    const statuses = new Set(gtasks.map((t) => t.status));
    const status = statuses.has('running') ? 'running' : statuses.has('draft') ? 'draft' : 'closed';
    items.push({
      id: first.id,
      task_ids: gtasks.map((t) => t.id),
      task_code: first.task_code,
      task_name: name,
      form_name: first.form_name ?? '',
      form_names: gtasks.map((t) => t.form_name).filter(Boolean),
      form_ids: gtasks.map((t) => t.form_id).filter((v: any) => v != null),
      cycle_type: first.cycle_type,
      due_at: fmtTime(first.current_due_at ?? first.due_at) || '—',
      due_at_raw: first.due_at ?? null,
      status: status as TaskItem['status'],
      target_folders: [...folderIds].map((id) => nameById.get(id) ?? `#${id}`),
      target_folder_ids: [...folderIds],
      submit_policy: first.submit_policy,
      remark: first.remark ?? null,
      completion_rate: target ? Math.min(1, completed / target) : 0,
      completed_count: completed,
      target_total: target,
      overdue: gtasks.some((t) => t.current_period_overdue),
    });
  }
  return items;
}

// 按任务名拆成 N 条后端 task(同名/同部门/同周期),立即 running 以便去填报。
export async function createTask(projectId: number, body: TaskInput): Promise<number> {
  for (const formId of body.form_ids) {
    await client.post('/form-fill/tasks', {
      project_id: projectId,
      form_id: formId,
      task_name: body.task_name,
      target_folder_ids: body.target_folder_ids,
      cycle_type: body.cycle_type,
      due_at: body.due_at,
      status: 'running',
      submit_policy: body.submit_policy ?? 'per_folder',
      remark: body.remark,
    });
  }
  return body.form_ids.length;
}

// 关闭/重开任务:前端一行=N 条后端 task(按任务名聚合),整组一起切状态。
export async function updateTaskStatus(taskIds: number[], status: 'running' | 'closed'): Promise<void> {
  await Promise.all(taskIds.map((id) => client.post(`/form-fill/tasks/${id}/status`, { status })));
}

// 编辑任务:把改动(名称/部门/周期/截止/策略)套到该组每条后端 task(表单不变)。
export async function updateTask(taskIds: number[], body: Omit<TaskInput, 'form_ids'>): Promise<void> {
  await Promise.all(taskIds.map((id) => client.put(`/form-fill/tasks/${id}`, {
    task_name: body.task_name,
    target_folder_ids: body.target_folder_ids,
    cycle_type: body.cycle_type,
    due_at: body.due_at,
    submit_policy: body.submit_policy ?? 'per_folder',
    remark: body.remark,
  })));
}

// 删除任务:整组每条后端 task 一起软删(已填报数据保留)。
export async function deleteTask(taskIds: number[]): Promise<void> {
  await Promise.all(taskIds.map((id) => client.delete(`/form-fill/tasks/${id}`)));
}

// 催办:对该组每条 task 触发一次 manual 提醒(扫未完成部门、发通知、记 reminder_log),汇总计数。
export async function remindTask(taskIds: number[]): Promise<{ folders: number; reminders: number }> {
  const results = await Promise.all(taskIds.map((id) => client.post(`/data-review/${id}/remind`, {}).then((r) => r.data)));
  return {
    folders: results.reduce((s, r) => s + (r?.pending_folder_count ?? 0), 0),
    reminders: results.reduce((s, r) => s + (r?.reminder_log_count ?? 0), 0),
  };
}

// 进度:聚合该组 N 条 task 的当期提交,按部门(folder)算"完成所有表"才算完成。
const STATUS_RANK: Record<string, number> = {
  pending: 0, overdue: 0, returned: 1, draft: 1, submitted: 2, approved: 3, written_back: 4,
};
export async function fetchTaskProgress(taskIds: number[] | number): Promise<TaskProgress> {
  const ids = Array.isArray(taskIds) ? taskIds : [taskIds];
  const [taskDatas, subsLists] = await Promise.all([
    Promise.all(ids.map((id) => client.get(`/form-fill/tasks/${id}`).then((r) => r.data))),
    Promise.all(ids.map((id) =>
      client.get('/form-fill/submissions', { params: { task_id: id, period_scope: 'current' } })
        .then((r) => r.data?.items ?? []))),
  ]);
  const first = taskDatas[0] ?? {};
  const folders = await fetchFolders(first.project_id);
  const nameById = new Map<number, string>(folders.map((f) => [f.id, f.folder_name]));
  const overdue = !!first.current_period_overdue;

  const folderIds = new Set<number>();
  taskDatas.forEach((t) => (t.target_folder_ids ?? []).forEach((id: number) => folderIds.add(id)));

  const departments: DeptProgress[] = [...folderIds].map((fid) => {
    const perForm: string[] = [];
    let rep: any = null; // 代表性提交(取最新),用于"查看提交"
    ids.forEach((_id, idx) => {
      const subs = (subsLists[idx] as any[]).filter((s) => s.folder_id === fid);
      if (subs.length) {
        const latest = subs.reduce((a, b) => (b.id > a.id ? b : a));
        perForm.push(latest.status);
        if (!rep || latest.id > rep.id) rep = latest;
      } else {
        perForm.push('pending');
      }
    });
    // rollup = 最不完成的那张表(部门要填完所有表才算完成)
    const roll = perForm.reduce((min, s) => (STATUS_RANK[s] < STATUS_RANK[min] ? s : min), perForm[0] ?? 'pending');
    let status: DeptFillStatus;
    if (roll === 'pending') status = overdue ? 'overdue' : 'pending';
    else if (roll === 'returned') status = 'draft';
    else status = roll as DeptFillStatus;
    return {
      folder_id: fid,
      folder_name: nameById.get(fid) ?? `#${fid}`,
      status,
      submitter: rep?.submitter_user,
      submitted_at: fmtTime(rep?.submitted_at) || undefined,
      submission_id: rep?.id,
    };
  });

  const completed = departments.filter((d) => DONE_STATUSES.has(d.status)).length;
  const target = departments.length;
  return {
    task_id: first.id,
    period_label: first.current_period_label ?? '—',
    period_start: fmtTime(first.current_period_start) || '—',
    period_end: fmtTime(first.current_period_end) || '—',
    due_at: fmtTime(first.current_due_at) || '—',
    overdue,
    target_total: target,
    completed_count: completed,
    completion_rate: target ? completed / target : 0,
    departments,
  };
}

// ── 库表「查看数据」:在线浏览 + 行内编辑业务表真实数据 ───────────────────
export async function fetchTableData(
  tableId: number,
  params: { page?: number; pageSize?: number; keyword?: string } = {},
): Promise<TableDataPage> {
  const res = await client.get(`/data-maintenance/${tableId}/data`, {
    params: { page: params.page ?? 1, page_size: params.pageSize ?? 20, keyword: params.keyword || undefined },
  });
  const d = res.data ?? {};
  return {
    columns: d.columns ?? [],
    rows: d.rows ?? [],
    total: d.total ?? 0,
    page: d.page ?? 1,
    page_size: d.page_size ?? 20,
    allow_insert_rows: d.allow_insert_rows ?? 0,
    allow_delete_rows: d.allow_delete_rows ?? 0,
    can_edit: Array.isArray(d.effective_actions) && d.effective_actions.includes('edit'),
  };
}

// 行内编辑:写前自动备份 + 逐字段变更日志。changes 只带改动行/改动字段。
export async function inlineUpdateRows(tableId: number, changes: InlineRowChange[]): Promise<any> {
  const res = await client.put(`/data-maintenance/${tableId}/inline-update`, { changes });
  return res.data;
}

// 当前主键最大值(用于新增行自动递增 id)。
export async function fetchMaxPk(tableId: number): Promise<number | null> {
  const res = await client.get(`/data-maintenance/${tableId}/max-pk`);
  const v = res.data?.max_value;
  return typeof v === 'number' ? v : (v != null && !isNaN(Number(v)) ? Number(v) : null);
}

// 批量新增:rows 每项 = {字段:值}(只含填了的字段)。写前自动备份。
export async function batchInsertRows(tableId: number, rows: Record<string, string>[]): Promise<any> {
  const res = await client.post(`/data-maintenance/${tableId}/batch-insert`, { rows });
  return res.data;
}

// 删除选中行:pk_values 每项 = 该行主键值(复合主键按 '|' 拼,即前端 rowKey)。
export async function deleteTableRows(tableId: number, pkValues: string[]): Promise<any> {
  const res = await client.delete(`/data-maintenance/${tableId}/rows`, { data: { pk_values: pkValues } });
  return res.data;
}

// 导出模板:后端直接回 Excel 文件(含隐藏元信息,改后可回传)。带 token 拉 blob。
export async function exportTableTemplate(
  tableId: number,
  exportType: 'all' | 'current' = 'all',
  keyword?: string,
): Promise<{ blob: Blob; filename: string }> {
  const res = await client.post(`/data-maintenance/${tableId}/export`, null, {
    params: { export_type: exportType, keyword: keyword || undefined },
    responseType: 'blob',
  });
  const cd = (res.headers['content-disposition'] || '') as string;
  const m = /filename\*?=(?:UTF-8'')?["']?([^"';]+)/i.exec(cd);
  const filename = m ? decodeURIComponent(m[1]) : `export_${tableId}.xlsx`;
  return { blob: res.data, filename };
}

// 清空表(写前自动整表备份)。
export async function clearTable(tableId: number): Promise<any> {
  const res = await client.delete(`/data-maintenance/${tableId}/clear`);
  return res.data;
}

// 批量导出(异步任务):创建 → 轮询 export-tasks → 下载 zip。
export async function createBatchExportTask(tableIds: number[]): Promise<string> {
  const res = await client.post('/data-maintenance/async-batch-export', { table_config_ids: tableIds });
  return res.data?.task_id;
}
export async function fetchExportTaskStatus(
  taskId: string,
): Promise<{ status: string; file_name?: string; error_message?: string } | null> {
  const res = await client.get('/data-maintenance/export-tasks', { params: { page: 1, page_size: 50 } });
  const t = (res.data?.items ?? []).find((x: any) => x.task_id === taskId);
  return t ? { status: t.status, file_name: t.file_name, error_message: t.error_message } : null;
}
export async function downloadExportTask(taskId: string): Promise<{ blob: Blob; filename: string }> {
  const res = await client.get(`/data-maintenance/export-tasks/${taskId}/download`, { responseType: 'blob' });
  const cd = (res.headers['content-disposition'] || '') as string;
  const m = /filename\*?=(?:UTF-8'')?["']?([^"';]+)/i.exec(cd);
  return { blob: res.data, filename: m ? decodeURIComponent(m[1]) : 'batch_export.zip' };
}

// ── 导入修订:上传平台模板 → 解析校验/差异(不写库)→ 确认回写 ──
export async function importTemplateUpload(tableId: number, file: File): Promise<ImportUploadResult> {
  const fd = new FormData();
  fd.append('file', file);
  const res = await client.post(`/data-maintenance/${tableId}/import`, fd);
  return res.data;
}
export async function fetchImportDiff(taskId: number): Promise<ImportDiff> {
  const res = await client.get(`/data-maintenance/import-tasks/${taskId}/diff`);
  return res.data;
}
export async function importWriteback(taskId: number): Promise<any> {
  const res = await client.post(`/data-maintenance/import-tasks/${taskId}/writeback`);
  return res.data;
}

// ── 新建表单(三落点:回写已纳管表 / 平台采集 / 新建表)──
export interface CreateFormInput {
  form_name: string;
  storage_mode: 'managed' | 'collect' | 'create';
  multi_row: boolean;
  table_config_id?: number;                 // managed
  datasource_id?: number;                   // create
  table_name?: string;                      // create
  fields?: { label: string; type: string; required: boolean }[]; // collect/create
}
// 表单停用/恢复(软删,数据保留)+ 删除(仅 0 提交硬删,否则后端拒绝)。
export async function archiveForm(formId: number, archived: boolean): Promise<void> {
  await client.put(`/form-fill/forms/${formId}/archive`, { archived });
}
export async function deleteForm(formId: number): Promise<{ deleted: boolean; form_name: string }> {
  const res = await client.delete(`/form-fill/forms/${formId}`);
  return res.data;
}

export async function createForm(projectId: number, body: CreateFormInput): Promise<void> {
  const payload: Record<string, any> = {
    project_id: projectId,
    form_name: body.form_name,
    storage_mode: body.storage_mode,
    form_type: 'single_table',
    submit_mode: 'review_writeback',
    status: 'draft',
    multi_row_enabled: body.multi_row,
  };
  if (body.storage_mode === 'managed') {
    payload.table_config_id = body.table_config_id;
  } else {
    // 物理列名由平台自动生成(field_N);中文名进 label,主键 id 自增。
    payload.collection = {
      datasource_id: body.storage_mode === 'create' ? body.datasource_id : undefined,
      table_name: body.storage_mode === 'create' ? body.table_name : undefined,
      table_alias: body.form_name,
      fields: (body.fields ?? []).map((c, i) => ({
        name: `field_${i + 1}`,
        type: c.type === 'text' || c.type === 'enum' ? 'string' : c.type,
        required: c.required,
        label: c.label,
      })),
    };
  }
  await client.post('/form-fill/forms', payload);
}

// ── 填报工作台:台账历史(业务表现有数据)+ 提交(多行批量) ──
// 历史行 = 业务表当前数据;字段按物理列名(= 设计 field_key)取值。
export async function fetchFormRows(formId: number): Promise<Record<string, string>[]> {
  const formRes = await client.get(`/form-fill/forms/${formId}`);
  const tableId = formRes.data?.table_config_id;
  if (!tableId) return [];
  const r = await client.get(`/data-maintenance/${tableId}/data`, { params: { page: 1, page_size: 50 } });
  return (r.data?.rows ?? []).map((row: any) => {
    const o: Record<string, string> = {};
    Object.keys(row).forEach((k) => { o[k] = row[k] == null ? '' : String(row[k]); });
    return o;
  });
}

// 提交填报(台账多行)→ 批量提交端点。pk 有值=覆盖更新,无值=新增追加。
// 仅 multi_row_enabled 的表单可走此路;单行表单后端会拒(需任务驱动单条提交)。
export interface FormFillRowInput { data: Record<string, string>; pk?: string }
export async function submitFormFill(formId: number, rows: FormFillRowInput[]): Promise<any> {
  const formRes = await client.get(`/form-fill/forms/${formId}`);
  const res = await client.post(`/form-fill/forms/${formId}/batches`, {
    folder_id: formRes.data?.folder_id,
    partial_policy: 'all_or_nothing',
    rows: rows.map((r) => ({ data: r.data, row_pk_value: r.pk || undefined })),
    submit: true,
  });
  return res.data;
}

// 批量导入:上传 zip/xlsx + datasource_id → 匹配库表(校验,不写库)。
export async function batchImportValidate(datasourceId: number, file: File): Promise<BatchImportValidate> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('datasource_id', String(datasourceId));
  const res = await client.post('/batch-manage/import/validate', fd);
  return res.data?.data ?? res.data;
}
// 确认导入:逐表生成导入任务+差异(仍未写库,需再对有差异的任务 importWriteback)。
export async function batchImportConfirm(batchImportId: string, tableConfigIds: number[]): Promise<BatchImportConfirmResult[]> {
  const res = await client.post('/batch-manage/import/confirm', {
    batch_import_id: batchImportId,
    table_config_ids: tableConfigIds,
  });
  return res.data?.data?.results ?? [];
}

export async function fetchForms(projectId: number): Promise<FormItem[]> {
  const res = await client.get('/form-fill/forms', { params: { project_id: projectId } });
  const items = res.data?.items ?? [];
  return items.map((f: any) => ({
    id: f.id,
    form_code: f.form_code,
    form_name: f.form_name,
    table_alias: f.table_alias ?? '',
    storage_mode: f.storage_mode,
    design_mode: f.design_mode,
    submit_mode: f.submit_mode,
    multi_row_enabled: f.multi_row_enabled,
    status: f.status,
    submission_total: f.submission_total ?? 0,
  }));
}

function mapTable(t: any): ManagedTable {
  return {
    id: t.id,
    datasource_id: t.datasource_id,
    datasource_name: t.datasource_name ?? '',
    db_name: t.db_name ?? '',
    table_name: t.table_name,
    table_alias: t.table_alias ?? '',
    table_comment: t.table_comment ?? '',
    field_count: t.field_count ?? 0,
    primary_key_fields: t.primary_key_fields ?? '',
    origin: t.origin ?? 'onboarded',
    structure_check_status: t.structure_check_status ?? 'normal',
    // 列表暂不回带 folder_id(待 §6.1 加法型端点);先归未归类
    folder_id: t.folder_id ?? null,
  };
}

export async function fetchTables(projectId: number): Promise<ManagedTable[]> {
  const res = await client.get('/table-config', { params: { project_id: projectId, page_size: 100 } });
  const rows = Array.isArray(res.data) ? res.data : (res.data?.items ?? []);
  return rows.map(mapTable);
}

export async function fetchTable(id: number): Promise<ManagedTable> {
  const res = await client.get(`/table-config/${id}`);
  return mapTable(res.data);
}

export async function fetchFields(tableId: number): Promise<FieldConfig[]> {
  const res = await client.get(`/field-config/${tableId}`);
  const rows = Array.isArray(res.data) ? res.data : (res.data?.items ?? []);
  return rows.map((f: any) => ({
    id: f.id,
    field_name: f.field_name,
    field_alias: f.field_alias ?? '',
    db_data_type: f.db_data_type,
    remark: f.remark ?? '',
    is_displayed: f.is_displayed,
    is_editable: f.is_editable,
    is_required: f.is_required,
    is_primary_key: f.is_primary_key,
    sensitivity_level: f.sensitivity_level ?? 'normal',
  }));
}

export async function fetchFolders(projectId: number): Promise<FolderNode[]> {
  const res = await client.get(`/projects/${projectId}/folders`);
  const items = res.data?.items ?? [];
  return items.map((f: any) => ({
    id: f.id,
    parent_id: f.parent_id ?? null,
    folder_name: f.folder_name,
    folder_type: f.folder_type,
  }));
}

// 库表纳管目录归类:把表移到某目录(folder_id=null 后端会落到根目录「默认目录」)。
export async function moveTableToFolder(tableId: number, folderId: number | null): Promise<void> {
  await client.put(`/table-config/${tableId}`, { folder_id: folderId });
}

// 单表明细:改表中文名/备注 + 逐字段改中文名/口径/可见性。
export async function updateTableConfig(tableId: number, patch: { table_alias?: string; table_comment?: string }): Promise<void> {
  await client.put(`/table-config/${tableId}`, patch);
}
export async function updateField(
  fieldId: number,
  patch: { field_alias?: string; remark?: string; is_displayed?: number; is_editable?: number; is_required?: number },
): Promise<void> {
  await client.put(`/field-config/${fieldId}`, patch);
}
export async function syncTableFields(tableId: number): Promise<any> {
  const res = await client.post(`/table-config/${tableId}/sync-fields`);
  return res.data;
}

// 结构巡检·列级差异:远程实时列 vs 已保存字段配置 → 新增/删除/类型变更明细。
export async function fetchStructureDiff(tableConfigId: number): Promise<StructureDiff> {
  const res = await client.get(`/table-config/${tableConfigId}/structure-diff`);
  return res.data;
}

export async function createFolder(
  projectId: number,
  body: { folder_name: string; parent_id?: number | null; folder_type?: string },
): Promise<FolderNode> {
  const res = await client.post(`/projects/${projectId}/folders`, body);
  const f = res.data ?? {};
  return { id: f.id, parent_id: f.parent_id ?? null, folder_name: f.folder_name, folder_type: f.folder_type };
}

export async function updateFolder(projectId: number, folderId: number, folderName: string): Promise<void> {
  await client.put(`/projects/${projectId}/folders/${folderId}`, { folder_name: folderName });
}

export async function deleteFolder(projectId: number, folderId: number): Promise<void> {
  await client.delete(`/projects/${projectId}/folders/${folderId}`);
}

// ── 组织部门(v6 审批管理 P1)。组织级,不绑 project。 ──
function _deptOut(d: any): Department {
  return {
    id: d.id,
    parent_id: d.parent_id ?? null,
    dept_name: d.dept_name,
    dept_code: d.dept_code ?? null,
    path: d.path,
    leader_user_id: d.leader_user_id ?? null,
    leader_name: d.leader_name ?? null,
    sort_no: d.sort_no ?? 0,
    status: d.status ?? 'enabled',
    remark: d.remark ?? null,
  };
}
export async function fetchDepartments(): Promise<Department[]> {
  const res = await client.get('/departments');
  return (res.data?.items ?? []).map(_deptOut);
}
export async function createDepartment(
  body: { dept_name: string; parent_id?: number | null; dept_code?: string | null; leader_user_id?: number | null; remark?: string | null },
): Promise<Department> {
  const res = await client.post('/departments', body);
  return _deptOut(res.data ?? {});
}
export async function updateDepartment(deptId: number, patch: DepartmentInput): Promise<Department> {
  const res = await client.put(`/departments/${deptId}`, patch);
  return _deptOut(res.data ?? {});
}
export async function moveDepartment(deptId: number, parentId: number | null): Promise<Department> {
  const res = await client.post(`/departments/${deptId}/move`, { parent_id: parentId });
  return _deptOut(res.data ?? {});
}
export async function deleteDepartment(deptId: number): Promise<{ deleted_department_count: number }> {
  const res = await client.delete(`/departments/${deptId}`);
  return res.data ?? { deleted_department_count: 0 };
}
export async function fetchUsers(): Promise<UserLite[]> {
  const res = await client.get('/users');
  return (res.data ?? []).map((u: any) => ({ id: u.id, username: u.username, display_name: u.display_name ?? null, role: u.role }));
}

// ── 审批流定义(v6 审批管理 P2.1) ──
function _flowOut(f: any): ApprovalFlow {
  return {
    id: f.id,
    flow_name: f.flow_name,
    biz_type: f.biz_type,
    scope_type: f.scope_type ?? 'global',
    scope_id: f.scope_id ?? null,
    status: f.status ?? 'enabled',
    is_default: f.is_default ?? 0,
    remark: f.remark ?? null,
    node_count: f.node_count ?? 0,
    nodes: f.nodes
      ? f.nodes.map((n: any) => ({
          id: n.id, node_key: n.node_key, node_type: n.node_type ?? 'approval',
          node_name: n.node_name, seq: n.seq,
          approver_source: n.approver_source, approver_value: n.approver_value ?? [],
          multi_mode: n.multi_mode ?? 'any', reject_strategy: n.reject_strategy ?? 'to_initiator',
        }))
      : undefined,
    edges: f.edges
      ? f.edges.map((e: any) => ({
          id: e.id, source_node_key: e.source_node_key, target_node_key: e.target_node_key,
          condition: e.condition ?? null, sort_no: e.sort_no ?? 0,
        }))
      : undefined,
  };
}
export async function fetchApprovalFlows(bizType?: string): Promise<ApprovalFlow[]> {
  const res = await client.get('/approval-flows', { params: bizType ? { biz_type: bizType } : {} });
  return (res.data?.items ?? []).map(_flowOut);
}
export async function fetchApprovalFlow(id: number): Promise<ApprovalFlow> {
  const res = await client.get(`/approval-flows/${id}`);
  return _flowOut(res.data ?? {});
}
export async function createApprovalFlow(body: ApprovalFlowInput): Promise<ApprovalFlow> {
  const res = await client.post('/approval-flows', body);
  return _flowOut(res.data ?? {});
}
export async function updateApprovalFlow(id: number, patch: Partial<ApprovalFlowInput>): Promise<ApprovalFlow> {
  const res = await client.put(`/approval-flows/${id}`, patch);
  return _flowOut(res.data ?? {});
}
export async function deleteApprovalFlow(id: number): Promise<void> {
  await client.delete(`/approval-flows/${id}`);
}

// ── 审批中心读(v6 审批管理 P2.3)。审批动作仍复用 reviewSubmission/reviewBatch。 ──
export async function fetchApprovalOverview(): Promise<ApprovalOverview> {
  const res = await client.get('/approval/overview');
  return res.data ?? { running: 0, approved: 0, returned: 0, rejected: 0, total: 0 };
}
export async function fetchApprovalInstances(status?: string): Promise<ApprovalInstanceItem[]> {
  const res = await client.get('/approval/instances', { params: status ? { status } : {} });
  return res.data?.items ?? [];
}
export async function fetchMyApprovalTasks(): Promise<ApprovalTaskItem[]> {
  const res = await client.get('/approval/my-tasks');
  return res.data?.items ?? [];
}

// 版本回退(整表备份)
export async function fetchBackupVersions(tableConfigId: number): Promise<BackupVersion[]> {
  const res = await client.get('/backup-versions', { params: { table_config_id: tableConfigId } });
  const items = res.data?.items ?? [];
  return items.map((b: any) => ({
    id: b.id,
    backup_version_no: b.backup_version_no,
    table_name: b.table_name,
    table_alias: b.table_alias,
    record_count: b.record_count,
    backup_time: b.backup_time,
    trigger_type: b.trigger_type,
    related_writeback_batch_no: b.related_writeback_batch_no,
    storage_status: b.storage_status,
    can_rollback: b.can_rollback,
  }));
}
// 跨表/跨来源备份版本列表(版本回退页用,分页+按表名/来源/操作人/时间筛)。
export async function fetchAllBackupVersions(params: {
  project_id?: number; table_name?: string; trigger_type?: string; operator_user?: string;
  start_time?: string; end_time?: string; page?: number; page_size?: number;
}): Promise<{ total: number; items: BackupVersion[] }> {
  const res = await client.get('/backup-versions', { params });
  const items = (res.data?.items ?? []).map((b: any) => ({
    id: b.id, backup_version_no: b.backup_version_no, table_name: b.table_name, table_alias: b.table_alias,
    datasource_name: b.datasource_name, record_count: b.record_count, backup_time: b.backup_time,
    trigger_type: b.trigger_type, related_writeback_batch_no: b.related_writeback_batch_no,
    storage_status: b.storage_status, can_rollback: b.can_rollback, operator_user: b.operator_user,
  }));
  return { total: res.data?.total ?? items.length, items };
}
export async function previewRollback(versionId: number): Promise<RollbackPreview> {
  const res = await client.get(`/backup-versions/${versionId}/preview`);
  return res.data;
}
export async function executeRollback(versionId: number): Promise<any> {
  const res = await client.post(`/backup-versions/${versionId}/rollback`);
  return res.data;
}

// ── 填报记录 / 审批 / 回写 / 撤销 ──────────────────────────────────────
// 后端 submission_to_item 形状 → console 类型。

// 后端时间戳是 ISO("2026-06-07T05:06:17.467714");列表只需 "YYYY-MM-DD HH:mm"。
function fmtTime(iso?: string | null): string {
  if (!iso) return '';
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(iso);
  return m ? `${m[1]} ${m[2]}` : iso;
}

// 新增追加/覆盖更新 由回写预演判定;未预演前为 '-'(按主键自动判定)。
function mapOperationType(s: any): SubmissionItem['operation_type'] {
  const op = s?.diff && typeof s.diff === 'object' ? s.diff.writeback_preview?.operation_type : undefined;
  if (op === 'insert_candidate') return 'insert';
  if (op === 'update_candidate') return 'update';
  return '-';
}

function mapSubmissionItem(s: any): SubmissionItem {
  return {
    id: s.id,
    submission_code: s.submission_code,
    form_name: s.form_name ?? '',
    submitter_user: s.submitter_user ?? '',
    status: s.status,
    operation_type: mapOperationType(s),
    period_label: s.submission_period_label ?? '-',
    submitted_at: fmtTime(s.submitted_at ?? s.updated_at ?? s.created_at),
  };
}

export async function fetchSubmissions(projectId: number): Promise<SubmissionItem[]> {
  const res = await client.get('/form-fill/submissions', { params: { project_id: projectId } });
  return (res.data?.items ?? []).map(mapSubmissionItem);
}

export async function fetchSubmissionDetail(id: number): Promise<SubmissionDetail> {
  // 默认 include_data=true,带回 data + form_schema。
  const res = await client.get(`/form-fill/submissions/${id}`);
  const s = res.data ?? {};
  const data: Record<string, any> = s.data ?? {};
  const fields: SubmissionField[] = ((s.form_schema?.fields ?? []) as any[])
    .filter((f) => f?.field_name)
    .map((f) => ({
      field_key: f.field_name,
      label: f.field_alias || f.field_name,
      value: data[f.field_name] == null ? '' : String(data[f.field_name]),
      is_pk: !!f.primary_key,
    }));
  return {
    id: s.id,
    submission_code: s.submission_code,
    form_name: s.form_name ?? '',
    submitter_user: s.submitter_user ?? '',
    status: s.status,
    operation_type: mapOperationType(s),
    period_label: s.submission_period_label ?? '-',
    fields,
  };
}

// 审批:approve=审核通过(→approved);return=退回(→returned)。
export async function reviewSubmission(
  id: number,
  action: 'approve' | 'return',
  comment?: string,
): Promise<SubmissionItem> {
  const res = await client.post(`/form-fill/submissions/${id}/review`, { action, comment });
  return mapSubmissionItem(res.data);
}

// 回写:预演 → 备份 → 执行(单次确认串行三步,任一步失败抛出后端 detail)。
export async function writebackSubmission(id: number): Promise<SubmissionItem> {
  await client.post(`/form-fill/submissions/${id}/writeback-preview`);
  await client.post(`/form-fill/submissions/${id}/prepare-writeback-backup`);
  const res = await client.post(`/form-fill/submissions/${id}/execute-writeback`, { confirm: true });
  return mapSubmissionItem(res.data);
}

// 撤销回写:按 FieldChangeLog 还原(update→旧值/insert→删行),状态回到 approved。
export async function undoWritebackSubmission(id: number): Promise<SubmissionItem> {
  const res = await client.post(`/form-fill/submissions/${id}/undo-writeback`);
  return mapSubmissionItem(res.data);
}

// ── 批量台账(批次)审批 / 回写 ──
// 批次按表单维度列出(后端只有 /forms/{id}/batches);form_name 由调用方补。
export async function fetchFormBatches(formId: number, status?: string): Promise<BatchItem[]> {
  const res = await client.get(`/form-fill/forms/${formId}/batches`, { params: status ? { status } : {} });
  return res.data?.items ?? [];
}

export async function fetchBatchDetail(batchId: number): Promise<BatchDetail> {
  const res = await client.get(`/form-fill/batches/${batchId}`);
  return res.data;
}

// 批次审批:approve=整批审核通过;return=整批退回(必填意见)。
export async function reviewBatch(batchId: number, action: 'approve' | 'return', comment?: string): Promise<BatchItem> {
  const res = await client.post(`/form-fill/batches/${batchId}/review`, { action, comment });
  return res.data;
}

// 批量回写:整批写回业务表(回写前自动整表备份),需显式 confirm。
export async function writebackBatch(batchId: number): Promise<BatchItem> {
  const res = await client.post(`/form-fill/batches/${batchId}/execute-writeback`, { confirm: true });
  return res.data;
}

// ── 日志管理(日志中心)──
export async function fetchLogModules(): Promise<string[]> {
  const res = await client.get('/logs/system/modules');
  return res.data?.items ?? [];
}
export async function fetchSystemLogs(params: import('./types').LogQuery): Promise<import('./types').LogPage<import('./types').SystemLogItem>> {
  const res = await client.get('/logs/system', { params });
  return res.data ?? { total: 0, items: [] };
}
export async function fetchWritebackLogs(params: import('./types').LogQuery): Promise<import('./types').LogPage<import('./types').WritebackLogItem>> {
  const res = await client.get('/logs/writeback', { params });
  return res.data ?? { total: 0, items: [] };
}
export async function fetchSchedulerLogs(params: import('./types').LogQuery): Promise<import('./types').LogPage<import('./types').SchedulerLogItem>> {
  const res = await client.get('/logs/scheduler', { params });
  return res.data ?? { total: 0, items: [] };
}

export async function fetchExportLogs(params: import('./types').LogQuery): Promise<import('./types').LogPage<import('./types').ExportLogItem>> {
  const res = await client.get('/logs/export', { params });
  return res.data ?? { total: 0, items: [] };
}
export async function fetchImportLogs(params: import('./types').LogQuery): Promise<import('./types').LogPage<import('./types').ImportLogItem>> {
  const res = await client.get('/logs/import', { params });
  return res.data ?? { total: 0, items: [] };
}
export async function fetchWritebackFieldChanges(
  writebackLogId: number,
  params: { field_name?: string; change_type?: string; page?: number; page_size?: number } = {},
): Promise<import('./types').LogPage<import('./types').FieldChangeItem>> {
  const res = await client.get(`/logs/writeback/${writebackLogId}/field-changes`, { params });
  return res.data ?? { total: 0, items: [] };
}

// 关于系统:版本/检查更新。后端读 version.txt 取 current_version,联网查 Gitee 最新版;
// 网络不可用时后端仍返回 current_version + error 文案,不抛错。
export async function checkUpdate(): Promise<import('./types').UpdateInfo> {
  const res = await client.get('/auth/check-update');
  return res.data ?? { current_version: '5.4.2', has_update: false };
}

// ── 离线授权(P6):状态 / 机器码 / 导入 license。均需 admin 角色。──
export async function fetchLicenseStatus(): Promise<import('./types').LicenseStatus> {
  const res = await client.get('/license/status');
  return res.data;
}
export async function fetchLicenseFingerprint(): Promise<import('./types').LicenseFingerprint> {
  const res = await client.get('/license/fingerprint');
  return res.data;
}
export async function importLicense(file: File): Promise<import('./types').LicenseImportResult> {
  const fd = new FormData();
  fd.append('file', file);
  const res = await client.post('/license/import', fd);
  return res.data;
}
export async function fetchLicenseStateLite(): Promise<import('./types').LicenseStateLite> {
  const res = await client.get('/license/state-lite');
  return res.data;
}
