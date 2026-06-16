import { useState, useEffect, useCallback } from 'react';
import {
  Alert, Card, Table, Tabs, Input, Select, DatePicker, Button, Tag, Row, Col, message, Modal,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  listSystemLogs, listSystemLogModules, listExportLogs, listImportLogs, listWritebackLogs, listSchedulerLogs, listFieldChanges,
  type SystemLog, type ExportLog, type ImportLog, type WritebackLogItem, type SchedulerLogItem, type FieldChangeItem,
} from '../../api/logs';
import { listDatasources } from '../../api/datasource';
import { listExportTasks, downloadExportTask, retryImportValidation, type ExportTaskItem } from '../../api/dataMaintenance';
import { useNavigate as useLogNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import AILogAnalysis from './AILogAnalysis';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import { useProjectContext } from '../../context/ProjectContext';
import { buildProjectScopedEmptyText, formatProjectScopeLabel } from '../../utils/projectScopeFeedback';
import {
  ACTION_COLUMN_WIDTH,
  DETAIL_PAGE_SIZE_OPTIONS,
  TIME_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
} from '../../utils/tableUi';

const { RangePicker } = DatePicker;

// ─── Shared Filter Bar ───
function FilterBar({
  dsOptions, filters, setFilters, onSearch, onReset, extraFields,
}: {
  dsOptions: { value: number; label: string }[];
  filters: Record<string, any>;
  setFilters: (f: Record<string, any>) => void;
  onSearch: () => void;
  onReset: () => void;
  extraFields?: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <PageToolbar>
        <Select placeholder={t('common.datasource')} allowClear style={{ width: 180 }}
          options={dsOptions} value={filters.datasource_id}
          onChange={v => setFilters({ ...filters, datasource_id: v })}
        />
        <Input placeholder={t('common.tableName')} allowClear style={{ width: 140 }}
          value={filters.table_name}
          onChange={e => setFilters({ ...filters, table_name: e.target.value })}
        />
      {extraFields}
        <Input placeholder={t('common.operator')} allowClear style={{ width: 120 }}
          value={filters.operator_user}
          onChange={e => setFilters({ ...filters, operator_user: e.target.value })}
        />
        <RangePicker showTime value={filters.timeRange}
          onChange={v => setFilters({ ...filters, timeRange: v })}
        />
      <Button type="primary" onClick={onSearch}>{t('common.search')}</Button>
      <Button onClick={onReset}>{t('common.reset')}</Button>
    </PageToolbar>
  );
}

const statusTag = (s: string) => {
  const colorMap: Record<string, string> = {
    success: 'green', failed: 'red', partial: 'orange', warning: 'gold',
    running: 'blue', validated: 'cyan', uploaded: 'default', confirmed: 'green',
  };
  return <Tag color={colorMap[s] || 'default'}>{s}</Tag>;
};

const fallbackSystemModules = (t: (key: string) => string) => [
  t('logCenter.moduleOptions.datasource'),
  t('logCenter.moduleOptions.tableConfig'),
  t('logCenter.moduleOptions.dataMaintenance'),
  t('logCenter.moduleOptions.dataScene'),
  t('logCenter.moduleOptions.formFill'),
  t('logCenter.moduleOptions.dataScene'),
  t('logCenter.moduleOptions.platformBackup'),
  t('logCenter.moduleOptions.versionRollback'),
  t('logCenter.moduleOptions.notification'),
  t('logCenter.moduleOptions.approval'),
  t('logCenter.moduleOptions.aiBatch'),
  t('logCenter.moduleOptions.scheduler'),
];

// value = backend API enum (keep Chinese), label key resolved at render site
const highRiskOperationItems: { value: string; labelKey: string }[] = [
  { value: '在线编辑', labelKey: 'logCenter.opType.onlineEdit' },
  { value: '单行新增', labelKey: 'logCenter.opType.singleRowAdd' },
  { value: '在线新增行', labelKey: 'logCenter.opType.onlineRowAdd' },
  { value: '批量新增行', labelKey: 'logCenter.opType.batchRowAdd' },
  { value: '删除数据', labelKey: 'logCenter.opType.deleteData' },
  { value: '删除数据行', labelKey: 'logCenter.opType.deleteDataRow' },
  { value: '清空表', labelKey: 'logCenter.opType.clearTable' },
  { value: '导出模板', labelKey: 'logCenter.opType.exportTemplate' },
  { value: '创建导出任务', labelKey: 'logCenter.opType.createExportTask' },
  { value: '异步导出模板', labelKey: 'logCenter.opType.asyncExportTemplate' },
  { value: '批量导出', labelKey: 'logCenter.opType.batchExport' },
  { value: '提交填报数据', labelKey: 'logCenter.opType.submitFormData' },
  { value: '保存填报草稿', labelKey: 'logCenter.opType.saveFormDraft' },
  { value: '更新填报草稿', labelKey: 'logCenter.opType.updateFormDraft' },
  { value: '复制填报草稿', labelKey: 'logCenter.opType.copyFormDraft' },
  { value: '审核通过', labelKey: 'logCenter.opType.approve' },
  { value: '退回填报', labelKey: 'logCenter.opType.rejectForm' },
  { value: '生成回写预演', labelKey: 'logCenter.opType.generateWritebackPreview' },
  { value: '生成回写前备份', labelKey: 'logCenter.opType.generatePreWritebackBackup' },
  { value: '执行填报回写', labelKey: 'logCenter.opType.executeFormWriteback' },
  { value: '关闭填报任务', labelKey: 'logCenter.opType.closeFormTask' },
  { value: '重开填报任务', labelKey: 'logCenter.opType.reopenFormTask' },
  { value: '执行回写', labelKey: 'logCenter.opType.executeWriteback' },
  { value: '执行回退', labelKey: 'logCenter.opType.executeRollback' },
  { value: '导入恢复', labelKey: 'logCenter.opType.importRestore' },
  { value: '创建场景', labelKey: 'logCenter.opType.createScene' },
  { value: '编辑场景副本', labelKey: 'logCenter.opType.editSceneCopy' },
  { value: '批量调整场景副本字段', labelKey: 'logCenter.opType.batchAdjustSceneCopyFields' },
  { value: '恢复场景', labelKey: 'logCenter.opType.restoreScene' },
  { value: '恢复场景版本', labelKey: 'logCenter.opType.restoreSceneVersion' },
  { value: '创建备份', labelKey: 'logCenter.opType.createBackup' },
  { value: '上传备份', labelKey: 'logCenter.opType.uploadBackup' },
  { value: '删除备份', labelKey: 'logCenter.opType.deleteBackup' },
  { value: '创建任务', labelKey: 'logCenter.opType.createTask' },
  { value: '编辑任务', labelKey: 'logCenter.opType.editTask' },
  { value: '删除任务', labelKey: 'logCenter.opType.deleteTask' },
  { value: '立即执行', labelKey: 'logCenter.opType.runNow' },
  { value: '创建渠道', labelKey: 'logCenter.opType.createChannel' },
  { value: '编辑渠道', labelKey: 'logCenter.opType.editChannel' },
  { value: '删除渠道', labelKey: 'logCenter.opType.deleteChannel' },
  { value: '测试渠道', labelKey: 'logCenter.opType.testChannel' },
  { value: '保存订阅', labelKey: 'logCenter.opType.saveSubscription' },
  { value: '创建用户', labelKey: 'logCenter.opType.createUser' },
  { value: '编辑用户', labelKey: 'logCenter.opType.editUser' },
  { value: '启用用户', labelKey: 'logCenter.opType.enableUser' },
  { value: '禁用用户', labelKey: 'logCenter.opType.disableUser' },
  { value: '重置密码', labelKey: 'logCenter.opType.resetPassword' },
  { value: '设置数据源权限', labelKey: 'logCenter.opType.setDatasourcePermission' },
  { value: '设置功能权限', labelKey: 'logCenter.opType.setFeaturePermission' },
];

// ─── System Logs Tab ───
function SystemLogTab({
  dsOptions: _dsOptions,
  moduleOptions,
  projectId,
  emptyText,
}: {
  dsOptions: { value: number; label: string }[];
  moduleOptions: { value: string; label: string }[];
  projectId?: number;
  emptyText: string;
}) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<SystemLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const defaultFilters = { datasource_id: undefined, table_name: '', target_name: '', operator_user: '', timeRange: null, operation_module: '', operation_type: '', operation_status: undefined };
  const [filters, setFilters] = useState<Record<string, any>>(defaultFilters);

  const applyFormFillFailureFilter = () => {
    setFilters({
      ...defaultFilters,
      operation_module: '填报管理',
      operation_status: 'failed',
    });
    setPage(1);
  };

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (filters.operation_module) params.operation_module = filters.operation_module;
      if (filters.operation_type) params.operation_type = filters.operation_type;
      if (filters.target_name) params.target_name = filters.target_name;
      if (filters.operator_user) params.operator_user = filters.operator_user;
      if (filters.operation_status) params.operation_status = filters.operation_status;
      if (filters.timeRange) {
        params.start_time = filters.timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = filters.timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listSystemLogs(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.system')); }
    finally { setLoading(false); }
  }, [page, pageSize, projectId, filters]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const columns: ColumnsType<SystemLog> = [
    { title: t('common.time'), dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('logCenter.module'), dataIndex: 'operation_module', width: 120 },
    { title: t('logCenter.operationType'), dataIndex: 'operation_type', width: 120 },
    { title: t('logCenter.target'), dataIndex: 'target_name', width: 180 },
    { title: t('common.status'), dataIndex: 'operation_status', width: 90, render: v => statusTag(v) },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('logCenter.details'), dataIndex: 'operation_message', ellipsis: true },
  ];

  return (
    <>
      <PageToolbar>
          <Select placeholder={t('logCenter.module')} allowClear style={{ width: 150 }}
            options={moduleOptions}
            value={filters.operation_module || undefined}
            onChange={v => setFilters({ ...filters, operation_module: v })}
          />
          <Select placeholder={t('logCenter.operationType')} allowClear showSearch style={{ width: 150 }}
            options={highRiskOperationItems.map(item => ({ value: item.value, label: t(item.labelKey) }))}
            value={filters.operation_type || undefined}
            onChange={v => setFilters({ ...filters, operation_type: v || '' })}
          />
          <Input placeholder={t('logCenter.target')} allowClear style={{ width: 160 }}
            value={filters.target_name}
            onChange={e => setFilters({ ...filters, target_name: e.target.value })}
          />
          <Input placeholder={t('common.operator')} allowClear style={{ width: 120 }}
            value={filters.operator_user}
            onChange={e => setFilters({ ...filters, operator_user: e.target.value })}
          />
          <Select placeholder={t('common.status')} allowClear style={{ width: 120 }}
            options={['success','failed','partial','warning'].map(v => ({ value: v, label: v }))}
            value={filters.operation_status}
            onChange={v => setFilters({ ...filters, operation_status: v })}
          />
          <RangePicker showTime value={filters.timeRange}
            onChange={v => setFilters({ ...filters, timeRange: v })}
          />
        <Button type="primary" onClick={() => { setPage(1); fetchData(); }}>{t('common.search')}</Button>
        <Button
          data-testid="form-fill-failed-audit-filter"
          danger
          onClick={applyFormFillFailureFilter}
        >
          {t('logCenter.formFillFailedAudit')}
        </Button>
        <Button onClick={() => { setFilters(defaultFilters); setPage(1); }}>{t('common.reset')}</Button>
      </PageToolbar>
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1040)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(emptyText)}
      />
    </>
  );
}

// ─── Export Logs Tab ───
function ExportLogTab({
  dsOptions,
  projectId,
  emptyText,
}: {
  dsOptions: { value: number; label: string }[];
  projectId?: number;
  emptyText: string;
}) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<ExportLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const defaultFilters = { datasource_id: undefined, table_name: '', operator_user: '', timeRange: null };
  const [filters, setFilters] = useState<Record<string, any>>(defaultFilters);

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (filters.datasource_id) params.datasource_id = filters.datasource_id;
      if (filters.table_name) params.table_name = filters.table_name;
      if (filters.operator_user) params.operator_user = filters.operator_user;
      if (filters.timeRange) {
        params.start_time = filters.timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = filters.timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listExportLogs(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.export')); }
    finally { setLoading(false); }
  }, [page, pageSize, projectId, filters]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const columns: ColumnsType<ExportLog> = [
    { title: t('logCenter.batchNo'), dataIndex: 'export_batch_no', width: 200 },
    { title: t('common.datasource'), dataIndex: 'datasource_name', width: 150 },
    { title: t('common.tableName'), dataIndex: 'table_name', width: 140, render: (v, r) => r.table_alias ? `${r.table_alias}（${v}）` : v },
    { title: t('logCenter.exportType'), dataIndex: 'export_type', width: 100 },
    { title: t('logCenter.rowCount'), dataIndex: 'row_count', width: 80 },
    { title: t('logCenter.fieldCount'), dataIndex: 'field_count', width: 80 },
    { title: t('logCenter.fileName'), dataIndex: 'file_name', width: 200, ellipsis: true },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('common.time'), dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
  ];

  return (
    <>
      <FilterBar dsOptions={dsOptions} filters={filters} setFilters={setFilters}
        onSearch={() => { setPage(1); fetchData(); }}
        onReset={() => { setFilters(defaultFilters); setPage(1); }}
      />
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1200)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(emptyText)}
      />
    </>
  );
}

// ─── Import Logs Tab ───
function ImportLogTab({
  dsOptions,
  projectId,
  onRetryNavigate,
  emptyText,
}: {
  dsOptions: { value: number; label: string }[];
  projectId?: number;
  onRetryNavigate?: (taskId: number) => void;
  emptyText: string;
}) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<ImportLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const defaultFilters = { datasource_id: undefined, table_name: '', operator_user: '', timeRange: null, validation_status: undefined };
  const [filters, setFilters] = useState<Record<string, any>>(defaultFilters);

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (filters.datasource_id) params.datasource_id = filters.datasource_id;
      if (filters.table_name) params.table_name = filters.table_name;
      if (filters.operator_user) params.operator_user = filters.operator_user;
      if (filters.validation_status) params.validation_status = filters.validation_status;
      if (filters.timeRange) {
        params.start_time = filters.timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = filters.timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listImportLogs(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.import')); }
    finally { setLoading(false); }
  }, [page, pageSize, projectId, filters]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const [retrying, setRetrying] = useState<number | null>(null);

  const handleRetry = async (taskId: number) => {
    setRetrying(taskId);
    try {
      const res = await retryImportValidation(taskId);
      const result = res.data;
      message.success(t('logCenter.retrySuccess'));
      fetchData();
      if (onRetryNavigate && result.task_id) {
        onRetryNavigate(result.task_id);
      }
    } catch (e: any) {
      const msg = e?.response?.data?.detail || t('logCenter.retryFailed');
      message.error(msg);
    } finally {
      setRetrying(null);
    }
  };

  const columns: ColumnsType<ImportLog> = [
    { title: t('logCenter.batchNo'), dataIndex: 'import_batch_no', width: 200 },
    { title: t('common.datasource'), dataIndex: 'datasource_name', width: 150 },
    { title: t('common.tableName'), dataIndex: 'table_name', width: 140, render: (v, r) => r.table_alias ? `${r.table_alias}（${v}）` : v },
    { title: t('logCenter.fileName'), dataIndex: 'import_file_name', width: 200, ellipsis: true },
    { title: t('logCenter.totalRows'), dataIndex: 'total_row_count', width: 80 },
    { title: t('logCenter.passedCount'), dataIndex: 'passed_row_count', width: 80 },
    { title: t('logCenter.failedCount'), dataIndex: 'failed_row_count', width: 80 },
    { title: t('logCenter.validationStatus'), dataIndex: 'validation_status', width: 100, render: v => statusTag(v) },
    { title: t('logCenter.importStatus'), dataIndex: 'import_status', width: 100, render: v => statusTag(v) },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('common.time'), dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('common.operation'), width: ACTION_COLUMN_WIDTH, fixed: 'right',
      render: (_: unknown, record: ImportLog) => {
        if (record.validation_status === 'failed' || record.validation_status === 'partial') {
          return (
            <Button
              type="link"
              size="small"
              loading={retrying === record.id}
              onClick={() => handleRetry(record.id)}
            >
              {t('logCenter.retry')}
            </Button>
          );
        }
        return null;
      },
    },
  ];

  return (
    <>
      <FilterBar dsOptions={dsOptions} filters={filters} setFilters={setFilters}
        onSearch={() => { setPage(1); fetchData(); }}
        onReset={() => { setFilters(defaultFilters); setPage(1); }}
        extraFields={
          <Select placeholder={t('logCenter.validationStatus')} allowClear style={{ width: 130 }}
            options={['success','failed','partial'].map(v => ({ value: v, label: v }))}
            value={filters.validation_status}
            onChange={v => setFilters({ ...filters, validation_status: v })}
          />
        }
      />
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1400)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(emptyText)}
      />
    </>
  );
}

// ─── Field Change Detail Modal ───
function FieldChangeModal({
  writebackLogId, open, onClose,
}: {
  writebackLogId: number; open: boolean; onClose: () => void;
}) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<FieldChangeItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [fieldNameFilter, setFieldNameFilter] = useState('');
  const [changeTypeFilter, setChangeTypeFilter] = useState<string | undefined>();

  const changeTypeTag = (s: string) => {
    const map: Record<string, { color: string; label: string }> = {
      update: { color: 'orange', label: t('logCenter.changeUpdate') },
      insert: { color: 'green', label: t('logCenter.changeInsert') },
      delete: { color: 'red', label: t('logCenter.changeDelete') },
    };
    const info = map[s] || { color: 'default', label: s };
    return <Tag color={info.color}>{info.label}</Tag>;
  };

  const fetchData = useCallback(async () => {
    if (!open || !writebackLogId) return;
    setLoading(true);
    try {
      const params: Record<string, unknown> = { page, page_size: pageSize };
      if (fieldNameFilter) params.field_name = fieldNameFilter;
      if (changeTypeFilter) params.change_type = changeTypeFilter;
      const res = await listFieldChanges(writebackLogId, params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch {
      message.error(t('logCenter.loadFailed.fieldChange'));
    } finally {
      setLoading(false);
    }
  }, [writebackLogId, open, page, pageSize, fieldNameFilter, changeTypeFilter]);

  useEffect(() => {
    if (open) {
      setPage(1);
      fetchData();
    }
  }, [open, writebackLogId]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const columns: ColumnsType<FieldChangeItem> = [
    { title: t('logCenter.rowPkValue'), dataIndex: 'row_pk_value', width: 180 },
    { title: t('logCenter.fieldNameCol'), dataIndex: 'field_name', width: 150 },
    {
      title: t('logCenter.oldValue'), dataIndex: 'old_value', ellipsis: true,
      render: (v: string | null) => v !== null ? <span style={{ color: '#999' }}>{v}</span> : <span style={{ color: '#ccc', fontStyle: 'italic' }}>NULL</span>,
    },
    {
      title: t('logCenter.newValue'), dataIndex: 'new_value', ellipsis: true,
      render: (v: string | null) => v !== null ? <span style={{ color: '#1890ff', fontWeight: 500 }}>{v}</span> : <span style={{ color: '#ccc', fontStyle: 'italic' }}>NULL</span>,
    },
    { title: t('logCenter.changeTypeCol'), dataIndex: 'change_type', width: 90, render: v => changeTypeTag(v) },
  ];

  return (
    <Modal
      title={t('logCenter.changeDetailTitle')}
      open={open}
      onCancel={onClose}
      footer={null}
      width={900}
      destroyOnClose
    >
      <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
        <Col>
          <Input placeholder={t('logCenter.fieldNameCol')} allowClear style={{ width: 150 }}
            value={fieldNameFilter}
            onChange={e => setFieldNameFilter(e.target.value)}
            onPressEnter={() => { setPage(1); fetchData(); }}
          />
        </Col>
        <Col>
          <Select placeholder={t('logCenter.changeTypeCol')} allowClear style={{ width: 120 }}
            value={changeTypeFilter}
            onChange={v => { setChangeTypeFilter(v); setPage(1); }}
            options={[
              { value: 'update', label: t('logCenter.changeUpdate') },
              { value: 'insert', label: t('logCenter.changeInsert') },
              { value: 'delete', label: t('logCenter.changeDelete') },
            ]}
          />
        </Col>
        <Col>
          <Button type="primary" onClick={() => { setPage(1); fetchData(); }}>{t('common.search')}</Button>
        </Col>
      </Row>
      <Table
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        scroll={tableScroll(800)}
        pagination={createStandardPagination({
          current: page, pageSize, total,
          pageSizeOptions: DETAIL_PAGE_SIZE_OPTIONS,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(t('common.noData'))}
        size="small"
      />
    </Modal>
  );
}

// ─── Writeback Logs Tab ───
function WritebackLogTab({
  dsOptions,
  projectId,
  initialBatchNo,
  emptyText,
}: {
  dsOptions: { value: number; label: string }[];
  projectId?: number;
  initialBatchNo?: string;
  emptyText: string;
}) {
  const { t } = useTranslation();
  const logNav = useLogNavigate();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<WritebackLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const defaultFilters = { datasource_id: undefined, table_name: '', operator_user: '', timeRange: null, writeback_status: undefined, writeback_batch_no: initialBatchNo || '', keyword: '' };
  const [filters, setFilters] = useState<Record<string, any>>(defaultFilters);

  // Field change detail modal
  const [detailModalOpen, setDetailModalOpen] = useState(false);
  const [selectedWbLogId, setSelectedWbLogId] = useState(0);

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (filters.datasource_id) params.datasource_id = filters.datasource_id;
      if (filters.table_name) params.table_name = filters.table_name;
      if (filters.operator_user) params.operator_user = filters.operator_user;
      if (filters.writeback_status) params.writeback_status = filters.writeback_status;
      if (filters.writeback_batch_no) params.writeback_batch_no = filters.writeback_batch_no;
      if (filters.keyword) params.keyword = filters.keyword;
      if (filters.timeRange) {
        params.start_time = filters.timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = filters.timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listWritebackLogs(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.writeback')); }
    finally { setLoading(false); }
  }, [page, pageSize, projectId, filters]);

  useEffect(() => { fetchData(); }, [fetchData]);

  useEffect(() => {
    if (initialBatchNo) {
      setFilters(prev => ({ ...prev, writeback_batch_no: initialBatchNo }));
      setPage(1);
    }
  }, [initialBatchNo]);

  const columns: ColumnsType<WritebackLogItem> = [
    { title: t('logCenter.batchNo'), dataIndex: 'writeback_batch_no', width: 200 },
    { title: t('common.datasource'), dataIndex: 'datasource_name', width: 150 },
    { title: t('common.tableName'), dataIndex: 'table_name', width: 140, render: (v, r) => r.table_alias ? `${r.table_alias}（${v}）` : v },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('logCenter.totalRows'), dataIndex: 'total_row_count', width: 80 },
    { title: t('logCenter.updated'), dataIndex: 'updated_row_count', width: 70 },
    { title: t('logCenter.inserted'), dataIndex: 'inserted_row_count', width: 70 },
    { title: t('logCenter.deleted'), dataIndex: 'deleted_row_count', width: 70 },
    { title: t('logCenter.failed'), dataIndex: 'failed_row_count', width: 70 },
    {
      title: t('logCenter.backupVersionNo'),
      dataIndex: 'backup_version_no',
      width: 200,
      render: (value?: string) => value ? (
        <Button
          type="link"
          size="small"
          style={{ padding: 0 }}
          onClick={() => logNav(`/version-rollback?backup_version_no=${encodeURIComponent(value)}`)}
        >
          {value}
        </Button>
      ) : '-',
    },
    { title: t('logCenter.details'), dataIndex: 'writeback_message', width: 260, ellipsis: true },
    { title: t('logCenter.operationTime'), dataIndex: 'started_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('common.status'), dataIndex: 'writeback_status', width: 100, render: v => statusTag(v) },
    {
      title: t('common.operation'), width: ACTION_COLUMN_WIDTH, fixed: 'right',
      render: (_: unknown, record: WritebackLogItem) => (
        <Button type="link" size="small" onClick={() => { setSelectedWbLogId(record.id); setDetailModalOpen(true); }}>
          {t('logCenter.changeDetail')}
        </Button>
      ),
    },
  ];

  return (
    <>
      <FilterBar dsOptions={dsOptions} filters={filters} setFilters={setFilters}
        onSearch={() => { setPage(1); fetchData(); }}
        onReset={() => { setFilters(defaultFilters); setPage(1); }}
        extraFields={
          <>
            <Input placeholder={t('logCenter.writebackBatch')} allowClear style={{ width: 190 }}
              value={filters.writeback_batch_no}
              onChange={e => setFilters({ ...filters, writeback_batch_no: e.target.value })}
            />
            <Input placeholder={t('logCenter.writebackKeyword')} allowClear style={{ width: 190 }}
              value={filters.keyword}
              onChange={e => setFilters({ ...filters, keyword: e.target.value })}
            />
            <Select placeholder={t('common.status')} allowClear style={{ width: 130 }}
              options={['success','failed','partial','running'].map(v => ({ value: v, label: v }))}
              value={filters.writeback_status}
              onChange={v => setFilters({ ...filters, writeback_status: v })}
            />
          </>
        }
      />
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1600)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(emptyText)}
      />
      <FieldChangeModal
        writebackLogId={selectedWbLogId}
        open={detailModalOpen}
        onClose={() => setDetailModalOpen(false)}
      />
    </>
  );
}

// ─── Export Tasks Tab (v2.3) ───
function ExportTaskTab({ projectId, emptyText }: { projectId?: number; emptyText: string }) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<ExportTaskItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const res = await listExportTasks({ project_id: projectId, page, page_size: pageSize });
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.exportTask')); }
    finally { setLoading(false); }
  }, [page, pageSize, projectId]);

  useEffect(() => { fetchData(); }, [fetchData]);

  // Auto refresh every 5s if there are processing tasks
  useEffect(() => {
    if (data.some(d => d.status === 'processing')) {
      const timer = setInterval(fetchData, 5000);
      return () => clearInterval(timer);
    }
  }, [data, fetchData]);

  const handleDownload = async (taskId: string, fileName?: string) => {
    try {
      const res = await downloadExportTask(taskId);
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = fileName || 'export.xlsx';
      a.click();
      window.URL.revokeObjectURL(url);
    } catch {
      message.error(t('logCenter.downloadFailed'));
    }
  };

  const columns: ColumnsType<ExportTaskItem> = [
    { title: t('logCenter.taskId'), dataIndex: 'task_id', width: 160 },
    { title: t('common.tableName'), dataIndex: 'table_alias', width: 150, render: (v, r) => v || r.table_name || '-' },
    { title: t('logCenter.exportType'), dataIndex: 'export_type', width: 100 },
    { title: t('logCenter.rowCount'), dataIndex: 'row_count', width: 80, render: v => v ?? '-' },
    {
      title: t('common.status'), dataIndex: 'status', width: 100,
      render: (v: string) => {
        const map: Record<string, { color: string; label: string }> = {
          processing: { color: 'blue', label: t('logCenter.statusProcessing') },
          completed: { color: 'green', label: t('logCenter.statusCompleted') },
          failed: { color: 'red', label: t('logCenter.statusFailed') },
        };
        const info = map[v] || { color: 'default', label: v };
        return <Tag color={info.color}>{info.label}</Tag>;
      },
    },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('logCenter.createdTime'), dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('logCenter.finishedTime'), dataIndex: 'finished_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('common.operation'), width: ACTION_COLUMN_WIDTH, fixed: 'right',
      render: (_: unknown, record: ExportTaskItem) => {
        if (record.status === 'completed') {
          return (
            <Button type="link" size="small" onClick={() => handleDownload(record.task_id, record.file_name || undefined)}>
              {t('common.download')}
            </Button>
          );
        }
        if (record.status === 'failed') {
          return <Tag color="red" style={{ fontSize: 11 }}>{record.error_message?.slice(0, 30) || t('logCenter.statusFailed')}</Tag>;
        }
        return <Tag color="blue">{t('logCenter.processing')}</Tag>;
      },
    },
  ];

  return (
    <>
      <div style={{ marginBottom: 12 }}>
        <Button onClick={() => fetchData()}>{t('common.refresh')}</Button>
      </div>
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1100)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(emptyText)}
      />
    </>
  );
}

// ─── Scheduler Logs Tab ───
function SchedulerLogTab() {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<SchedulerLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const defaultFilters = { task_name: '', task_type: undefined, status: undefined, timeRange: null };
  const [filters, setFilters] = useState<Record<string, any>>(defaultFilters);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, unknown> = { page, page_size: pageSize };
      if (filters.task_name) params.task_name = filters.task_name;
      if (filters.task_type) params.task_type = filters.task_type;
      if (filters.status) params.status = filters.status;
      if (filters.timeRange) {
        params.start_time = filters.timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = filters.timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listSchedulerLogs(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch { message.error(t('logCenter.loadFailed.scheduler')); }
    finally { setLoading(false); }
  }, [page, pageSize, filters]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const taskTypeLabel = (type?: string) => {
    const map: Record<string, string> = {
      health_check: t('scheduler.typeHealthCheck'),
      platform_backup: t('scheduler.typePlatformBackup'),
      data_export: t('scheduler.typeDataExport'),
    };
    return type ? (map[type] || type) : '-';
  };

  const columns: ColumnsType<SchedulerLogItem> = [
    { title: t('scheduler.taskName'), dataIndex: 'task_name', width: 180 },
    { title: t('scheduler.taskType'), dataIndex: 'task_type', width: 130, render: taskTypeLabel },
    { title: t('common.status'), dataIndex: 'status', width: 100, render: v => statusTag(v) },
    { title: t('scheduler.startedAt'), dataIndex: 'started_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('scheduler.finishedAt'), dataIndex: 'finished_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('scheduler.resultSummary'), dataIndex: 'result_summary', width: 300, ellipsis: true },
    { title: t('scheduler.errorMessage'), dataIndex: 'error_message', width: 260, ellipsis: true },
  ];

  return (
    <>
      <PageToolbar>
        <Input placeholder={t('scheduler.taskName')} allowClear style={{ width: 180 }}
          value={filters.task_name}
          onChange={e => setFilters({ ...filters, task_name: e.target.value })}
        />
        <Select placeholder={t('scheduler.taskType')} allowClear style={{ width: 150 }}
          value={filters.task_type}
          options={[
            { value: 'health_check', label: t('scheduler.typeHealthCheck') },
            { value: 'platform_backup', label: t('scheduler.typePlatformBackup') },
            { value: 'data_export', label: t('scheduler.typeDataExport') },
          ]}
          onChange={v => setFilters({ ...filters, task_type: v })}
        />
        <Select placeholder={t('common.status')} allowClear style={{ width: 130 }}
          value={filters.status}
          options={['success', 'failed', 'running'].map(v => ({ value: v, label: v }))}
          onChange={v => setFilters({ ...filters, status: v })}
        />
        <RangePicker showTime value={filters.timeRange}
          onChange={v => setFilters({ ...filters, timeRange: v })}
        />
        <Button type="primary" onClick={() => { setPage(1); fetchData(); }}>{t('common.search')}</Button>
        <Button onClick={() => { setFilters(defaultFilters); setPage(1); }}>{t('common.reset')}</Button>
      </PageToolbar>
      <Table rowKey="id" columns={columns} dataSource={data} loading={loading}
        scroll={tableScroll(1280)}
        pagination={createStandardPagination({ current: page, pageSize, total,
          showTotal: (total) => t('common.total', { count: total }),
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
        })}
        locale={createTableLocale(t('common.noData'))}
      />
    </>
  );
}

// ─── Main Component ───
export default function LogCenter() {
  const { t } = useTranslation();
  const {
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions,
  } = useProjectContext();
  const [dsOptions, setDsOptions] = useState<{ value: number; label: string }[]>([]);
  const [systemModuleOptions, setSystemModuleOptions] = useState<{ value: string; label: string }[]>([]);
  const logNav = useLogNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get('tab') || 'system';
  const writebackBatchNoParam = searchParams.get('writeback_batch_no') || '';
  const validTabs = new Set(['system', 'export', 'export-tasks', 'import', 'writeback', 'scheduler', 'ai-analysis']);
  const [activeTab, setActiveTab] = useState(validTabs.has(tabParam) ? tabParam : 'system');

  useEffect(() => {
    if (!projectId) return;
    setDsOptions([]);
    listDatasources({ project_id: projectId }).then(res => {
      const list = Array.isArray(res.data) ? res.data : [];
      setDsOptions(list.map((d: any) => ({ value: d.id, label: d.datasource_name })));
    });
  }, [projectId]);

  useEffect(() => {
    listSystemLogModules().then(res => {
      const modules = Array.isArray(res.data.items) ? res.data.items : [];
      setSystemModuleOptions(modules.map(module => ({ value: module, label: module })));
    }).catch(() => {
      setSystemModuleOptions([]);
    });
  }, []);

  const handleRetryNavigate = (taskId: number) => {
    logNav(`/data-maintenance/diff/${taskId}`);
  };

  useEffect(() => {
    setActiveTab(validTabs.has(tabParam) ? tabParam : 'system');
  }, [tabParam]);

  const handleTabChange = (key: string) => {
    setActiveTab(key);
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set('tab', key);
    if (key !== 'writeback') {
      nextParams.delete('writeback_batch_no');
    }
    setSearchParams(nextParams, { replace: true });
  };

  const moduleOptions = systemModuleOptions.length
    ? systemModuleOptions
    : fallbackSystemModules(t).map(module => ({ value: module, label: module }));
  const scopeLabel = formatProjectScopeLabel(projectId, folderId, currentProject, currentFolder);
  const logEmptyText = buildProjectScopedEmptyText({
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions,
    fallbackText: t('common.noData'),
    noPermissionText: t('logCenter.noPermissionText', { scope: scopeLabel }),
  });

  const items = [
    { key: 'system', label: t('logCenter.systemLog'), children: <SystemLogTab dsOptions={dsOptions} moduleOptions={moduleOptions} projectId={projectId} emptyText={logEmptyText} /> },
    { key: 'export', label: t('logCenter.exportLog'), children: <ExportLogTab dsOptions={dsOptions} projectId={projectId} emptyText={logEmptyText} /> },
    { key: 'export-tasks', label: t('logCenter.exportTasks'), children: <ExportTaskTab projectId={projectId} emptyText={logEmptyText} /> },
    { key: 'import', label: t('logCenter.importLog'), children: <ImportLogTab dsOptions={dsOptions} projectId={projectId} emptyText={logEmptyText} onRetryNavigate={handleRetryNavigate} /> },
    { key: 'writeback', label: t('logCenter.writebackLog'), children: <WritebackLogTab dsOptions={dsOptions} projectId={projectId} emptyText={logEmptyText} initialBatchNo={writebackBatchNoParam} /> },
    { key: 'scheduler', label: t('logCenter.schedulerLog'), children: <SchedulerLogTab /> },
    { key: 'ai-analysis', label: '🤖 ' + t('aiLog.tabTitle'), children: <AILogAnalysis /> },
  ];

  return (
    <>
      <PageHeader title={t('logCenter.title')} description={t('pageIntro.logCenter')} />
      {!permissionLoading && projectId && !effectiveActions.length ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message={t('logCenter.noPermissionAlert')}
          description={logEmptyText}
        />
      ) : null}
      <Card>
      <Tabs activeKey={activeTab} onChange={handleTabChange} items={items} />
      </Card>
    </>
  );
}
