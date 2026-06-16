import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  DatePicker,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import {
  DeleteOutlined,
  EyeOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  addDataSceneTables,
  bulkAdjustSceneItemDate,
  createDataScene,
  deleteDataSceneItem,
  getDataScene,
  getSceneItemData,
  listDataScenes,
  listSceneDateRules,
  previewDataScene,
  restoreDataScene,
  saveSceneDateRules,
  suggestSceneDateRules,
  updateSceneItemData,
  type DataScene,
  type DataSceneDetail,
  type DataSceneItem,
  type DataSceneJob,
  type SceneDataColumn,
  type SceneDataRow,
  type SceneDateRule,
  type SceneRestorePreview,
  type SceneRestorePreviewItem,
} from '../../api/dataScene';
import { listDatasources, type Datasource } from '../../api/datasource';
import { listTableConfigs, type TableConfig } from '../../api/tableConfig';
import { formatBeijingTime } from '../../utils/formatTime';
import {
  TIME_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
} from '../../utils/tableUi';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import BatchActionBar from '../../components/BatchActionBar';
import DetailDrawer, { DETAIL_DRAWER_WIDTH, WIDE_DETAIL_DRAWER_WIDTH } from '../../components/DetailDrawer';
import DangerConfirmContent from '../../components/DangerConfirmContent';
import ExecutionResultContent from '../../components/ExecutionResultContent';
import { useProjectContext } from '../../context/ProjectContext';

const { Text } = Typography;
type RestoreSourceType = 'scene' | 'snapshot';
type DateRuleType = 'shift_by_apply_date' | 'set_apply_date' | 'keep';

const statusColor: Record<string, string> = {
  creating: 'processing',
  ready: 'green',
  partial: 'orange',
  failed: 'red',
  restored: 'blue',
  archived: 'default',
  running: 'processing',
  success: 'green',
};

const statusTextKey: Record<string, string> = {
  creating: 'dataScene.statusCreating',
  ready: 'dataScene.statusReady',
  partial: 'dataScene.statusPartial',
  failed: 'dataScene.statusFailed',
  restored: 'dataScene.statusRestored',
  archived: 'dataScene.statusArchived',
  running: 'dataScene.statusRunning',
  success: 'dataScene.statusSuccess',
};

function renderStatus(status: string, t: TFunction) {
  return <Tag color={statusColor[status] || 'default'}>{statusTextKey[status] ? t(statusTextKey[status]) : status}</Tag>;
}

function isDateLikeColumn(column: SceneDataColumn) {
  const dtype = (column.db_data_type || '').toLowerCase();
  const name = (column.field_name || '').toLowerCase();
  return (
    ['date', 'time', 'timestamp', 'datetime'].some(part => dtype.includes(part))
    || ['date', 'time', 'day', 'month', 'year', '日期', '时间'].some(part => name.includes(part))
  );
}

function dateRuleRowKey(record: Pick<SceneDateRule, 'scene_item_id' | 'field_name'>) {
  return `${record.scene_item_id}-${record.field_name}`;
}

function isAuditDateRule(record: SceneDateRule) {
  const fieldName = (record.field_name || '').toLowerCase();
  const remark = record.remark || '';
  return (
    remark.includes('审计')
    || [
      'created',
      'create_',
      'updated',
      'update_',
      'modified',
      'gmt_create',
      'gmt_modified',
      'create_time',
      'update_time',
    ].some(part => fieldName.includes(part))
  );
}

export default function DataScenePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<DataScene[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [keyword, setKeyword] = useState('');
  const [datasourceId, setDatasourceId] = useState<number | undefined>();
  const [status, setStatus] = useState<string | undefined>();
  const { projectId } = useProjectContext();

  const [datasources, setDatasources] = useState<Datasource[]>([]);
  const [tables, setTables] = useState<TableConfig[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [createLoading, setCreateLoading] = useState(false);
  const [selectedCreateDs, setSelectedCreateDs] = useState<number | undefined>();
  const [scopeType, setScopeType] = useState<'all_managed' | 'selected'>('selected');
  const [form] = Form.useForm();

  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detail, setDetail] = useState<DataSceneDetail | null>(null);
  const [detailTables, setDetailTables] = useState<TableConfig[]>([]);
  const [addTablesOpen, setAddTablesOpen] = useState(false);
  const [addTableIds, setAddTableIds] = useState<number[]>([]);
  const [addTablesLoading, setAddTablesLoading] = useState(false);
  const [removingItemId, setRemovingItemId] = useState<number | null>(null);
  const [restoreLoading, setRestoreLoading] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewRecord, setPreviewRecord] = useState<DataScene | null>(null);
  const [previewApplyDate, setPreviewApplyDate] = useState<string | undefined>();
  const [previewSourceType, setPreviewSourceType] = useState<RestoreSourceType>('scene');
  const [previewData, setPreviewData] = useState<SceneRestorePreview | null>(null);

  const [editorOpen, setEditorOpen] = useState(false);
  const [editorItem, setEditorItem] = useState<DataSceneItem | null>(null);
  const [editorLoading, setEditorLoading] = useState(false);
  const [editorColumns, setEditorColumns] = useState<SceneDataColumn[]>([]);
  const [editorRows, setEditorRows] = useState<SceneDataRow[]>([]);
  const [editorTotal, setEditorTotal] = useState(0);
  const [editorPage, setEditorPage] = useState(1);
  const [editorPageSize, setEditorPageSize] = useState(20);
  const [editorKeyword, setEditorKeyword] = useState('');
  const [editorChanges, setEditorChanges] = useState<Record<string, Record<string, string | number | null>>>({});
  const [bulkDateOpen, setBulkDateOpen] = useState(false);
  const [bulkDateLoading, setBulkDateLoading] = useState(false);
  const [bulkDateForm] = Form.useForm();

  const [rulesOpen, setRulesOpen] = useState(false);
  const [rulesLoading, setRulesLoading] = useState(false);
  const [dateRules, setDateRules] = useState<SceneDateRule[]>([]);
  const [selectedRuleKeys, setSelectedRuleKeys] = useState<string[]>([]);
  const [bulkRuleType, setBulkRuleType] = useState<DateRuleType>('shift_by_apply_date');
  const [bulkRuleOffsetDays, setBulkRuleOffsetDays] = useState(0);
  const [bulkRulePreserveTime, setBulkRulePreserveTime] = useState(true);

  const fetchDatasources = useCallback(async () => {
    if (!projectId) {
      setDatasources([]);
      return;
    }
    const res = await listDatasources({ project_id: projectId });
    setDatasources(res.data.filter(ds => ds.status === 'enabled'));
  }, [projectId]);

  const fetchTables = useCallback(async (dsId?: number) => {
    if (!dsId || !projectId) {
      setTables([]);
      return;
    }
    const res = await listTableConfigs({
      project_id: projectId,
      datasource_id: dsId,
      status: 'enabled',
      page: 1,
      page_size: 500,
    });
    setTables(res.data);
  }, [projectId]);

  const currentDetailTableIds = new Set(detail?.items.map(item => item.table_config_id) || []);
  const addableDetailTables = detailTables.filter(table => !currentDetailTableIds.has(table.id));
  const canEditScene = Boolean(detail?.effective_actions?.includes('edit'));
  const canRestoreScene = (record?: DataScene | null) => Boolean(record?.effective_actions?.includes('restore_scene'));
  const canEditSceneItem = (record?: DataSceneItem | null) => Boolean(record?.effective_actions?.includes('edit'));

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (keyword.trim()) params.keyword = keyword.trim();
      if (datasourceId) params.datasource_id = datasourceId;
      if (status) params.status = status;
      const res = await listDataScenes(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.loadScenesFailed'));
    } finally {
      setLoading(false);
    }
  }, [datasourceId, keyword, page, pageSize, projectId, status, t]);

  useEffect(() => {
    fetchDatasources().catch(() => message.error(t('dataScene.loadDatasourcesFailed')));
  }, [fetchDatasources]);

  useEffect(() => {
    setPage(1);
    setDatasourceId(undefined);
    setSelectedRuleKeys([]);
  }, [projectId]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const openCreate = () => {
    form.resetFields();
    setScopeType('selected');
    setSelectedCreateDs(undefined);
    setTables([]);
    setCreateOpen(true);
  };

  const handleDatasourceChange = (value?: number) => {
    setSelectedCreateDs(value);
    form.setFieldsValue({ table_config_ids: [] });
    fetchTables(value).catch(() => message.error(t('dataScene.loadTablesFailed')));
  };

  const handleCreate = async (values: {
    scene_name: string;
    datasource_id: number;
    scope_type: 'all_managed' | 'selected';
    table_config_ids?: number[];
    baseline_date?: { format: (fmt: string) => string };
    remark?: string;
  }) => {
    if (!projectId) {
      message.warning(t('dataScene.selectProjectFirst'));
      return;
    }
    setCreateLoading(true);
    try {
      await createDataScene({
        project_id: projectId,
        scene_name: values.scene_name,
        datasource_id: values.datasource_id,
        scope_type: values.scope_type,
        table_config_ids: values.scope_type === 'selected' ? values.table_config_ids || [] : [],
        baseline_date: values.baseline_date?.format('YYYY-MM-DD'),
        remark: values.remark,
      });
      message.success(t('dataScene.createSuccess'));
      setCreateOpen(false);
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.createFailed'));
    } finally {
      setCreateLoading(false);
    }
  };

  const openDetail = async (record: DataScene) => {
    setDetailOpen(true);
    setDetailLoading(true);
    setAddTablesOpen(false);
    setAddTableIds([]);
    try {
      const res = await getDataScene(record.id);
      setDetail(res.data);
    } catch {
      message.error(t('dataScene.loadDetailFailed'));
    } finally {
      setDetailLoading(false);
    }
  };

  const openAddSceneTables = async () => {
    if (!detail) return;
    setAddTablesOpen(true);
    setAddTableIds([]);
    setAddTablesLoading(true);
    try {
      const res = await listTableConfigs({
        project_id: detail.project_id || projectId,
        datasource_id: detail.datasource_id,
        status: 'enabled',
        page: 1,
        page_size: 500,
      });
      setDetailTables(res.data);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.loadAddableTablesFailed'));
    } finally {
      setAddTablesLoading(false);
    }
  };

  const handleAddSceneTables = async () => {
    if (!detail) return;
    if (!addTableIds.length) {
      message.info(t('dataScene.selectTablesToAdd'));
      return;
    }
    setAddTablesLoading(true);
    try {
      const res = await addDataSceneTables(detail.id, { table_config_ids: addTableIds });
      setDetail(res.data);
      setAddTablesOpen(false);
      setAddTableIds([]);
      message.success(t('dataScene.addTablesSuccess', { count: addTableIds.length }));
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.addTablesFailed'));
    } finally {
      setAddTablesLoading(false);
    }
  };

  const handleRemoveSceneItem = async (item: DataSceneItem) => {
    if (!detail) return;
    setRemovingItemId(item.id);
    try {
      const res = await deleteDataSceneItem(detail.id, item.id);
      setDetail(res.data);
      if (editorItem?.id === item.id) {
        setEditorOpen(false);
        setEditorItem(null);
      }
      message.success(t('dataScene.removeTableSuccess'));
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.removeTableFailed'));
    } finally {
      setRemovingItemId(null);
    }
  };

  const makeRowKey = (row: SceneDataRow) => JSON.stringify(row.pk_values);

  const fetchEditorData = useCallback(async (sceneId: number, itemId: number, nextPage = editorPage, nextPageSize = editorPageSize) => {
    setEditorLoading(true);
    try {
      const res = await getSceneItemData(sceneId, itemId, {
        page: nextPage,
        page_size: nextPageSize,
        keyword: editorKeyword || undefined,
      });
      setEditorColumns(res.data.columns);
      setEditorRows(res.data.rows);
      setEditorTotal(res.data.total);
      setEditorPage(nextPage);
      setEditorPageSize(nextPageSize);
      setEditorChanges({});
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.loadCopyFailed'));
    } finally {
      setEditorLoading(false);
    }
  }, [editorKeyword, editorPage, editorPageSize, t]);

  const openEditor = (item: DataSceneItem) => {
    if (!detail) return;
    setEditorItem(item);
    setEditorOpen(true);
    setEditorPage(1);
    setEditorKeyword('');
    fetchEditorData(detail.id, item.id, 1, editorPageSize);
  };

  const handleCellChange = (row: SceneDataRow, fieldName: string, value: string) => {
    const key = makeRowKey(row);
    setEditorRows(prev => prev.map(item => item === row ? {
      ...item,
      data: { ...item.data, [fieldName]: value },
    } : item));
    setEditorChanges(prev => ({
      ...prev,
      [key]: {
        ...(prev[key] || {}),
        [fieldName]: value,
      },
    }));
  };

  const handleSaveEditor = async () => {
    if (!detail || !editorItem) return;
    const changes = Object.entries(editorChanges).map(([key, updates]) => ({
      pk_values: JSON.parse(key) as Record<string, string | number | null>,
      updates,
    }));
    if (!changes.length) {
      message.info(t('dataScene.noChangesToSave'));
      return;
    }
    setEditorLoading(true);
    try {
      const res = await updateSceneItemData(detail.id, editorItem.id, changes);
      message.success(t('dataScene.saveRowsSuccess', { count: res.data.updated }));
      fetchEditorData(detail.id, editorItem.id);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.saveCopyFailed'));
    } finally {
      setEditorLoading(false);
    }
  };

  const dateEditableColumns = editorColumns.filter(column => !!column.is_editable && !column.is_primary_key && isDateLikeColumn(column));

  const openBulkDateAdjust = () => {
    if (!dateEditableColumns.length) {
      message.info(t('dataScene.noDateFieldsToAdjust'));
      return;
    }
    bulkDateForm.resetFields();
    bulkDateForm.setFieldsValue({
      field_name: dateEditableColumns[0].field_name,
      rule_type: 'shift_by_apply_date',
      offset_days: 0,
      preserve_time: true,
    });
    setBulkDateOpen(true);
  };

  const handleBulkDateAdjust = async (values: {
    field_name: string;
    rule_type: 'shift_by_apply_date' | 'set_apply_date';
    baseline_date?: { format: (fmt: string) => string };
    apply_date?: { format: (fmt: string) => string };
    offset_days?: number;
    preserve_time?: boolean;
  }) => {
    if (!detail || !editorItem) return;
    setBulkDateLoading(true);
    try {
      const res = await bulkAdjustSceneItemDate(detail.id, editorItem.id, {
        field_name: values.field_name,
        rule_type: values.rule_type,
        baseline_date: values.baseline_date?.format('YYYY-MM-DD') || detail.baseline_date,
        apply_date: values.apply_date?.format('YYYY-MM-DD'),
        offset_days: Number(values.offset_days || 0),
        preserve_time: values.preserve_time ? 1 : 0,
      });
      message.success(t('dataScene.bulkAdjustDone', { updated: res.data.updated_row_count, skipped: res.data.skipped_row_count }));
      setBulkDateOpen(false);
      fetchEditorData(detail.id, editorItem.id);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.bulkAdjustFailed'));
    } finally {
      setBulkDateLoading(false);
    }
  };

  const openRules = async () => {
    if (!detail) return;
    setRulesOpen(true);
    setRulesLoading(true);
    setSelectedRuleKeys([]);
    try {
      const current = await listSceneDateRules(detail.id);
      if (current.data.items.length) {
        setDateRules(current.data.items);
      } else {
        const suggested = await suggestSceneDateRules(detail.id);
        setDateRules(suggested.data.items);
      }
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.loadDateRulesFailed'));
    } finally {
      setRulesLoading(false);
    }
  };

  const patchRule = (idx: number, patch: Partial<SceneDateRule>) => {
    setDateRules(prev => prev.map((rule, i) => i === idx ? { ...rule, ...patch } : rule));
  };

  const applyRulePatch = (predicate: (rule: SceneDateRule) => boolean, patch: Partial<SceneDateRule>) => {
    setDateRules(prev => prev.map(rule => predicate(rule) ? { ...rule, ...patch } : rule));
  };

  const enableBusinessDateRules = () => {
    applyRulePatch(rule => !isAuditDateRule(rule), {
      enabled: 1,
      rule_type: 'shift_by_apply_date',
      offset_days: 0,
      preserve_time: 1,
    });
    message.success(t('dataScene.enableBusinessDateSuccess'));
  };

  const disableAuditDateRules = () => {
    applyRulePatch(isAuditDateRule, {
      enabled: 0,
      rule_type: 'keep',
      offset_days: 0,
    });
    message.success(t('dataScene.disableAuditDateSuccess'));
  };

  const applyBulkRuleToSelected = () => {
    if (!selectedRuleKeys.length) {
      message.info(t('dataScene.selectRulesToApply'));
      return;
    }
    const selected = new Set(selectedRuleKeys);
    applyRulePatch(rule => selected.has(dateRuleRowKey(rule)), {
      enabled: bulkRuleType === 'keep' ? 0 : 1,
      rule_type: bulkRuleType,
      offset_days: bulkRuleOffsetDays,
      preserve_time: bulkRulePreserveTime ? 1 : 0,
    });
    message.success(t('dataScene.appliedToSelectedRules', { count: selectedRuleKeys.length }));
  };

  const applyBulkRuleToEnabled = () => {
    applyRulePatch(rule => !!rule.enabled, {
      rule_type: bulkRuleType,
      offset_days: bulkRuleOffsetDays,
      preserve_time: bulkRulePreserveTime ? 1 : 0,
    });
    message.success(t('dataScene.appliedToAllEnabledRules'));
  };

  const handleSaveRules = async () => {
    if (!detail) return;
    setRulesLoading(true);
    try {
      const res = await saveSceneDateRules(detail.id, dateRules);
      message.success(t('dataScene.saveRulesSuccess', { count: res.data.saved }));
      setRulesOpen(false);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.saveRulesFailed'));
    } finally {
      setRulesLoading(false);
    }
  };

  const loadRestorePreview = async (
    record: DataScene,
    applyDate?: string,
    sourceType: RestoreSourceType = previewSourceType,
  ) => {
    setPreviewLoading(true);
    try {
      const res = await previewDataScene(record.id, {
        source_type: sourceType,
        apply_date: sourceType === 'scene' ? applyDate : undefined,
      });
      setPreviewData(res.data);
    } catch (err: unknown) {
      setPreviewData(null);
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.previewFailed'));
    } finally {
      setPreviewLoading(false);
    }
  };

  const openRestorePreview = (record: DataScene) => {
    setPreviewRecord(record);
    setPreviewApplyDate(undefined);
    setPreviewSourceType('scene');
    setPreviewData(null);
    setPreviewOpen(true);
    loadRestorePreview(record, undefined, 'scene');
  };

  const handleConfirmRestore = async () => {
    if (!previewRecord) return;
    if (previewData?.blocking_warnings?.length) {
      message.warning(t('dataScene.blockingRiskWarning'));
      return;
    }
    setRestoreLoading(true);
    try {
      const res = await restoreDataScene(previewRecord.id, {
        source_type: previewSourceType,
        confirm: true,
        apply_date: previewSourceType === 'scene' ? previewApplyDate : undefined,
      });
      const resultText = t('dataScene.restoreResultText', { tableCount: res.data.restored_table_count, rowCount: res.data.restored_row_count, batchNo: res.data.apply_batch_no });
      const firstWritebackBatch = res.data.writeback_batches?.[0];
      const openResultModal = res.data.status === 'partial' || res.data.warnings?.length ? Modal.warning : Modal.success;
      openResultModal({
        title: resultText,
        width: 560,
        okText: t('dataScene.btnClose'),
        content: (
          <ExecutionResultContent
            status={res.data.status === 'partial' || res.data.warnings?.length ? 'warning' : 'success'}
            message={res.data.status === 'partial' || res.data.warnings?.length ? t('dataScene.restoreDoneWithWarning') : t('dataScene.restoreDoneToRealTable')}
            description={res.data.warnings?.[0]}
            items={[
              { label: t('dataScene.itemScene'), value: res.data.scene_no },
              { label: t('dataScene.itemRestoreBatch'), value: res.data.apply_batch_no },
              { label: t('dataScene.itemWritebackBatchCount'), value: t('dataScene.countItems', { count: res.data.writeback_batches?.length || 0 }) },
              { label: t('dataScene.itemAutoBackupCount'), value: t('dataScene.countItems', { count: res.data.pre_backups?.length || 0 }) },
              { label: t('dataScene.itemRestoreScope'), value: t('dataScene.scopeTablesRows', { tableCount: res.data.restored_table_count, rowCount: res.data.restored_row_count }) },
            ]}
            onViewLog={() => {
              Modal.destroyAll();
              navigate(firstWritebackBatch
                ? `/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(firstWritebackBatch)}`
                : '/log-center?tab=writeback');
            }}
          />
        ),
      });
      if (res.data.status === 'partial' || res.data.warnings?.length) {
        message.warning(t('dataScene.restoreWarningAuditCreated'));
      } else {
        message.success(t('dataScene.restoreSuccessAuditCreated'));
      }
      setPreviewOpen(false);
      fetchData();
      if (detail?.id === previewRecord.id) {
        const detailRes = await getDataScene(previewRecord.id);
        setDetail(detailRes.data);
      }
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || t('dataScene.restoreFailed'));
    } finally {
      setRestoreLoading(false);
    }
  };

  const columns: ColumnsType<DataScene> = [
    { title: t('dataScene.colSceneNo'), dataIndex: 'scene_no', width: 190 },
    { title: t('dataScene.colSceneName'), dataIndex: 'scene_name', width: 180 },
    { title: t('dataScene.colDatasource'), dataIndex: 'datasource_name', width: 150 },
    {
      title: t('dataScene.colScope'),
      dataIndex: 'scope_type',
      width: 110,
      render: value => value === 'all_managed' ? t('dataScene.scopeAllManaged') : t('dataScene.scopeSelected'),
    },
    { title: t('dataScene.colStatus'), dataIndex: 'status', width: 100, render: value => renderStatus(value, t) },
    { title: t('dataScene.colBaselineDate'), dataIndex: 'baseline_date', width: 120 },
    { title: t('dataScene.colTableCount'), dataIndex: 'table_count', width: 80 },
    { title: t('dataScene.colRowCount'), dataIndex: 'total_row_count', width: 100 },
    { title: t('dataScene.colCreator'), dataIndex: 'operator_user', width: 100 },
    { title: t('dataScene.colCreatedAt'), dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('dataScene.colActions'),
      fixed: 'right',
      width: 180,
      render: (_, record) => (
        <Space>
          <Button type="link" size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            {t('dataScene.btnDetail')}
          </Button>
          <Button
            type="link"
            size="small"
            danger
	            icon={<PlayCircleOutlined />}
	            loading={restoreLoading}
	            disabled={!['ready', 'partial', 'restored'].includes(record.status) || !canRestoreScene(record)}
	            title={!canRestoreScene(record) ? t('dataScene.noRestorePermission') : undefined}
	            onClick={() => openRestorePreview(record)}
	          >
            {t('dataScene.btnRestore')}
          </Button>
        </Space>
      ),
    },
  ];

  const itemColumns: ColumnsType<DataSceneItem> = [
    {
      title: t('dataScene.colTableName'),
      dataIndex: 'table_name',
      width: 190,
      render: (value, record) => record.table_alias ? `${record.table_alias}（${value}）` : value,
    },
    { title: t('dataScene.colStatus'), dataIndex: 'copy_status', width: 90, render: value => renderStatus(value, t) },
    { title: t('dataScene.colRowCount'), dataIndex: 'record_count', width: 90 },
    { title: t('dataScene.colSnapshotTable'), dataIndex: 'snapshot_table_name', width: 220 },
    { title: t('dataScene.colSceneTable'), dataIndex: 'scene_table_name', width: 220 },
    {
      title: t('dataScene.colStructure'),
      width: 90,
      render: (_, record) => record.structure_hash === record.current_structure_hash
        ? <Tag color="green">{t('dataScene.structureSame')}</Tag>
        : <Tag color="orange">{t('dataScene.structureChanged')}</Tag>,
    },
    { title: t('dataScene.colError'), dataIndex: 'error_message', width: 220 },
    {
      title: t('dataScene.colActions'),
      fixed: 'right',
      width: 190,
      render: (_, record) => (
        <Space size={4}>
	          <Button type="link" size="small" disabled={record.copy_status !== 'success' || !canEditSceneItem(record)} onClick={() => openEditor(record)}>
	            {t('dataScene.btnEditCopy')}
	          </Button>
          <Popconfirm
            title={t('dataScene.removeSceneTableTitle')}
            description={t('dataScene.removeSceneTableDesc')}
            okText={t('dataScene.btnRemove')}
            cancelText={t('dataScene.btnCancel')}
            okButtonProps={{ danger: true, loading: removingItemId === record.id }}
	            disabled={(detail?.items.length || 0) <= 1 || !canEditSceneItem(record)}
	            onConfirm={() => handleRemoveSceneItem(record)}
	          >
            <Button
              type="link"
              size="small"
              danger
              icon={<DeleteOutlined />}
              loading={removingItemId === record.id}
	              disabled={(detail?.items.length || 0) <= 1 || !canEditSceneItem(record)}
	            >
              {t('dataScene.btnRemove')}
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const jobColumns: ColumnsType<DataSceneJob> = [
    { title: t('dataScene.colBatchNo'), dataIndex: 'apply_batch_no', width: 210 },
    { title: t('dataScene.colStatus'), dataIndex: 'status', width: 90, render: value => renderStatus(value, t) },
    { title: t('dataScene.colSource'), dataIndex: 'source_type', width: 90, render: value => value === 'scene' ? t('dataScene.sourceScene') : t('dataScene.sourceSnapshot') },
    { title: t('dataScene.colTableCount'), dataIndex: 'table_count', width: 80 },
    { title: t('dataScene.colRowCount'), dataIndex: 'total_row_count', width: 90 },
    { title: t('dataScene.colOperator'), dataIndex: 'operator_user', width: 100 },
    { title: t('dataScene.colFinishedAt'), dataIndex: 'finished_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('dataScene.colActions'),
      fixed: 'right',
      width: 130,
      render: (_, record) => (
        <Button
          type="link"
          size="small"
          onClick={() => navigate(`/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(record.apply_batch_no)}`)}
        >
          {t('dataScene.btnViewWritebackLog')}
        </Button>
      ),
    },
  ];

  const editorTableColumns: ColumnsType<SceneDataRow> = editorColumns.map(column => ({
    title: column.field_alias || column.field_name,
    dataIndex: ['data', column.field_name],
    width: column.is_primary_key ? 150 : 180,
    render: (_value, row) => {
      const value = row.data[column.field_name];
      if (!column.is_editable) {
        return <Text code>{value ?? ''}</Text>;
      }
      return (
        <Input
          size="small"
          value={value === null || value === undefined ? '' : String(value)}
          onChange={event => handleCellChange(row, column.field_name, event.target.value)}
        />
      );
    },
  }));

  const dateRuleColumns: ColumnsType<SceneDateRule> = [
    {
      title: t('dataScene.colTable'),
      width: 180,
      render: (_, record) => record.table_alias ? `${record.table_alias}（${record.table_name}）` : record.table_name,
    },
    {
      title: t('dataScene.colField'),
      width: 180,
      render: (_, record) => record.field_alias ? `${record.field_alias}（${record.field_name}）` : record.field_name,
    },
    {
      title: t('dataScene.colEnabled'),
      width: 80,
      render: (_, record, idx) => (
        <Switch size="small" checked={!!record.enabled} onChange={checked => patchRule(idx, { enabled: checked ? 1 : 0 })} />
      ),
    },
    {
      title: t('dataScene.colRule'),
      width: 190,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={record.rule_type}
          style={{ width: 170 }}
          onChange={value => patchRule(idx, { rule_type: value })}
          options={[
            { value: 'shift_by_apply_date', label: t('dataScene.ruleShiftByApplyDate') },
            { value: 'set_apply_date', label: t('dataScene.ruleSetApplyDate') },
            { value: 'keep', label: t('dataScene.ruleKeep') },
          ]}
        />
      ),
    },
    {
      title: t('dataScene.colOffsetDays'),
      width: 110,
      render: (_, record, idx) => (
        <InputNumber
          size="small"
          value={record.offset_days}
          style={{ width: 90 }}
          onChange={value => patchRule(idx, { offset_days: Number(value || 0) })}
        />
      ),
    },
    {
      title: t('dataScene.colPreserveTime'),
      width: 110,
      render: (_, record, idx) => (
        <Switch size="small" checked={!!record.preserve_time} onChange={checked => patchRule(idx, { preserve_time: checked ? 1 : 0 })} />
      ),
    },
    { title: t('dataScene.colRemark'), dataIndex: 'remark', width: 220 },
  ];

  const previewColumns: ColumnsType<SceneRestorePreviewItem> = [
    {
      title: t('dataScene.colTable'),
      dataIndex: 'table_name',
      width: 190,
      render: (value, record) => record.table_alias ? `${record.table_alias}（${value}）` : value,
    },
    {
      title: t('dataScene.colStructure'),
      dataIndex: 'structure_status',
      width: 90,
      render: value => {
        if (value === 'same') return <Tag color="green">{t('dataScene.structureSame')}</Tag>;
        if (value === 'changed') return <Tag color="orange">{t('dataScene.structureChanged')}</Tag>;
        return <Tag color="red">{t('dataScene.structureMissingConfig')}</Tag>;
      },
    },
    { title: t('dataScene.colCurrentRowCount'), dataIndex: 'source_row_count', width: 100 },
    { title: t('dataScene.colRestoreRowCount'), dataIndex: 'restore_row_count', width: 110 },
    {
      title: t('dataScene.colDateRule'),
      width: 100,
      render: (_, record) => record.enabled_date_rule_count ? t('dataScene.countRules', { count: record.enabled_date_rule_count }) : '-',
    },
    {
      title: t('dataScene.colDateSample'),
      width: 330,
      render: (_, record) => record.date_rule_samples.length ? (
        <Space direction="vertical" size={2}>
          {record.date_rule_samples.slice(0, 3).map((sample, idx) => (
            <Text code key={`${sample.field_name}-${idx}`}>
              {sample.field_alias || sample.field_name}: {String(sample.old_value ?? '')} =&gt; {String(sample.new_value ?? '')}
            </Text>
          ))}
          {record.date_rule_samples.length > 3 && <Text type="secondary">{t('dataScene.moreSamples', { count: record.date_rule_samples.length - 3 })}</Text>}
        </Space>
      ) : '-',
    },
    {
      title: t('dataScene.colHint'),
      width: 260,
      render: (_, record) => {
        const messages = [...record.blocking_warnings, ...record.warnings];
        if (!messages.length) return <Tag color="green">{t('dataScene.restorable')}</Tag>;
        return (
          <Space direction="vertical" size={2}>
            {messages.slice(0, 2).map(text => <Text type="warning" key={text}>{text}</Text>)}
            {messages.length > 2 && <Text type="secondary">{t('dataScene.moreHints', { count: messages.length - 2 })}</Text>}
          </Space>
        );
      },
    },
  ];

  return (
    <>
      <PageHeader
        title={t('menu.dataScene')}
        description={t('pageIntro.dataScene')}
        actions={[
          <Button key="refresh" icon={<ReloadOutlined />} onClick={fetchData}>{t('dataScene.btnRefresh')}</Button>,
          <Button key="create" type="primary" icon={<PlusOutlined />} onClick={openCreate}>{t('dataScene.btnCreate')}</Button>,
        ]}
      />

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message={t('dataScene.pageAlert')}
      />

      <PageToolbar>
        <Select
          allowClear
          placeholder={t('dataScene.colDatasource')}
          style={{ width: 220 }}
          value={datasourceId}
          onChange={value => { setDatasourceId(value); setPage(1); }}
          options={datasources.map(ds => ({ value: ds.id, label: ds.datasource_name }))}
        />
        <Select
          allowClear
          placeholder={t('dataScene.colStatus')}
          style={{ width: 150 }}
          value={status}
          onChange={value => { setStatus(value); setPage(1); }}
          options={[
            { value: 'ready', label: t('dataScene.statusReady') },
            { value: 'partial', label: t('dataScene.statusPartial') },
            { value: 'restored', label: t('dataScene.statusRestored') },
            { value: 'failed', label: t('dataScene.statusFailed') },
          ]}
        />
        <Input.Search
          allowClear
          placeholder={t('dataScene.searchScenePlaceholder')}
          style={{ width: 260 }}
          value={keyword}
          onChange={event => setKeyword(event.target.value)}
          onSearch={() => { setPage(1); fetchData(); }}
        />
      </PageToolbar>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        scroll={tableScroll(1400)}
        locale={createTableLocale()}
        pagination={createStandardPagination({
          current: page,
          pageSize,
          total,
          showTotal: count => t('dataScene.totalCount', { count }),
          onChange: (nextPage, nextPageSize) => {
            setPage(nextPage);
            setPageSize(nextPageSize);
          },
        })}
      />

      <Modal
        title={t('dataScene.btnCreate')}
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createLoading}
        okText={t('dataScene.okStartVersioning')}
        width={680}
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ scope_type: 'selected' }}
          onFinish={handleCreate}
        >
          <Form.Item name="scene_name" label={t('dataScene.colSceneName')} rules={[{ required: true, message: t('dataScene.sceneNameRequired') }]}>
            <Input placeholder={t('dataScene.sceneNamePlaceholder')} maxLength={128} />
          </Form.Item>
          <Form.Item name="datasource_id" label={t('dataScene.colDatasource')} rules={[{ required: true, message: t('dataScene.datasourceRequired') }]}>
            <Select
              placeholder={t('dataScene.datasourcePlaceholder')}
              options={datasources.map(ds => ({ value: ds.id, label: ds.datasource_name }))}
              onChange={handleDatasourceChange}
            />
          </Form.Item>
          <Form.Item name="scope_type" label={t('dataScene.scopeLabel')}>
            <Radio.Group onChange={event => setScopeType(event.target.value)}>
              <Radio.Button value="selected">{t('dataScene.scopeSelectedTables')}</Radio.Button>
              <Radio.Button value="all_managed">{t('dataScene.scopeAllManaged')}</Radio.Button>
            </Radio.Group>
          </Form.Item>
          {scopeType === 'selected' && (
            <Form.Item
              name="table_config_ids"
              label={t('dataScene.managedTablesLabel')}
              rules={[{ required: true, message: t('dataScene.atLeastOneTableRequired') }]}
            >
              <Select
                mode="multiple"
                placeholder={selectedCreateDs ? t('dataScene.selectManagedTables') : t('dataScene.selectDatasourceFirst')}
                disabled={!selectedCreateDs}
                optionFilterProp="label"
                options={tables.map(table => ({
                  value: table.id,
                  label: table.table_alias ? `${table.table_alias}（${table.table_name}）` : table.table_name,
                }))}
              />
            </Form.Item>
          )}
          {scopeType === 'all_managed' && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message={tables.length ? t('dataScene.willVersionAllWithCount', { count: tables.length }) : t('dataScene.willVersionAll')}
            />
          )}
          <Form.Item name="baseline_date" label={t('dataScene.colBaselineDate')}>
            <DatePicker style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label={t('dataScene.colRemark')}>
            <Input.TextArea rows={3} maxLength={500} placeholder={t('dataScene.remarkPlaceholder')} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('dataScene.restorePreviewTitle')}
        open={previewOpen}
        onCancel={() => setPreviewOpen(false)}
        onOk={handleConfirmRestore}
        okText={t('dataScene.okConfirmRestore')}
        cancelText={t('dataScene.btnCancel')}
        width={1040}
        confirmLoading={restoreLoading}
        okButtonProps={{ danger: true, disabled: !previewData?.can_restore || previewLoading || !canRestoreScene(previewRecord) }}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message={t('dataScene.previewAlert')}
          />
          <Space wrap>
            <Text>{t('dataScene.restoreSourceLabel')}</Text>
            <Radio.Group
              value={previewSourceType}
              onChange={event => {
                const nextType = event.target.value as RestoreSourceType;
                setPreviewSourceType(nextType);
                if (previewRecord) {
                  loadRestorePreview(previewRecord, previewApplyDate, nextType);
                }
              }}
            >
              <Radio.Button value="scene">{t('dataScene.sourceScene')}</Radio.Button>
              <Radio.Button value="snapshot">{t('dataScene.sourceSnapshot')}</Radio.Button>
            </Radio.Group>
            <Text>{t('dataScene.applyDateLabel')}</Text>
            <DatePicker
              style={{ width: 220 }}
              placeholder={t('dataScene.defaultToday')}
              disabled={previewSourceType === 'snapshot'}
              onChange={value => {
                const nextValue = value ? value.format('YYYY-MM-DD') : undefined;
                setPreviewApplyDate(nextValue);
                if (previewRecord) {
                  loadRestorePreview(previewRecord, nextValue, previewSourceType);
                }
              }}
            />
            <Button
              onClick={() => previewRecord && loadRestorePreview(previewRecord, previewApplyDate, previewSourceType)}
              loading={previewLoading}
            >
              {t('dataScene.btnRePreview')}
            </Button>
          </Space>
          {previewData && (
            <DangerConfirmContent
              message={t('dataScene.dangerConfirmMessage')}
              description={t('dataScene.dangerConfirmDesc')}
              items={[
                { label: t('dataScene.itemScene'), value: previewData.scene_name },
                { label: t('dataScene.itemRestoreSource'), value: previewData.source_type === 'scene' ? t('dataScene.sourceScene') : t('dataScene.sourceSnapshot') },
                { label: t('dataScene.applyDateLabel'), value: previewData.apply_date },
                { label: t('dataScene.itemAffectedScope'), value: t('dataScene.scopeTablesRows', { tableCount: previewData.table_count, rowCount: previewData.total_restore_rows }) },
              ]}
              warnings={[
                t('dataScene.warningApplyDateRules', { count: previewData.enabled_date_rule_count }),
                t('dataScene.warningAuditTrace'),
              ]}
            />
          )}
          {previewData && (
            <Descriptions bordered size="small" column={3}>
              <Descriptions.Item label={t('dataScene.itemScene')}>{previewData.scene_name}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.itemRestoreSource')}>{previewData.source_type === 'scene' ? t('dataScene.sourceScene') : t('dataScene.sourceSnapshot')}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colBaselineDate')}>{previewData.baseline_date || '-'}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.applyDateLabel')}>{previewData.apply_date}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colTableCount')}>{previewData.table_count}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.itemCurrentTotalRows')}>{previewData.total_source_rows}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.itemRestoreTotalRows')}>{previewData.total_restore_rows}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colDateRule')}>{t('dataScene.countRules', { count: previewData.enabled_date_rule_count })}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.itemPreviewConclusion')} span={2}>
                {previewData.can_restore ? <Tag color="green">{t('dataScene.restorable')}</Tag> : <Tag color="red">{t('dataScene.needHandleRisk')}</Tag>}
              </Descriptions.Item>
            </Descriptions>
          )}
          {!!previewData?.blocking_warnings.length && (
            <Alert
              type="error"
              showIcon
              message={t('dataScene.blockingRiskTitle')}
              description={(
                <Space direction="vertical" size={2}>
                  {previewData.blocking_warnings.map(text => <Text key={text}>{text}</Text>)}
                </Space>
              )}
            />
          )}
          {!!previewData?.warnings.length && (
            <Alert
              type="warning"
              showIcon
              message={t('dataScene.warningHintsTitle')}
              description={(
                <Space direction="vertical" size={2}>
                  {previewData.warnings.map(text => <Text key={text}>{text}</Text>)}
                </Space>
              )}
            />
          )}
          <Table
            size="small"
            rowKey="item_id"
            columns={previewColumns}
            dataSource={previewData?.items || []}
            loading={previewLoading}
            pagination={false}
            scroll={tableScroll(1200, 360)}
            locale={createTableLocale()}
          />
        </Space>
      </Modal>

      <DetailDrawer
        title={detail ? t('dataScene.detailTitleWithName', { name: detail.scene_name }) : t('dataScene.detailTitle')}
        subtitle={t('dataScene.detailSubtitle')}
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        width={DETAIL_DRAWER_WIDTH}
        actions={detail && (
          <Space>
	            <Button icon={<PlusOutlined />} disabled={!['ready', 'partial', 'restored'].includes(detail.status) || !canEditScene} onClick={openAddSceneTables}>
	              {t('dataScene.btnAddSceneTable')}
	            </Button>
	            <Button type="primary" disabled={!canEditScene} onClick={openRules}>{t('dataScene.btnConfigDateRules')}</Button>
	            <Button danger icon={<PlayCircleOutlined />} disabled={!['ready', 'partial', 'restored'].includes(detail.status) || !canRestoreScene(detail)} onClick={() => openRestorePreview(detail)}>
	              {t('dataScene.btnRestoreToReal')}
	            </Button>
          </Space>
        )}
      >
        {detail && (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label={t('dataScene.colSceneNo')}>{detail.scene_no}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colStatus')}>{renderStatus(detail.status, t)}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colDatasource')}>{detail.datasource_name}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colScope')}>{detail.scope_type === 'all_managed' ? t('dataScene.scopeAllManaged') : t('dataScene.scopeSelected')}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colBaselineDate')}>{detail.baseline_date || '-'}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colCreator')}>{detail.operator_user}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colTableCount')}>{detail.table_count}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colRowCount')}>{detail.total_row_count}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colCreatedAt')}>{formatBeijingTime(detail.created_at)}</Descriptions.Item>
              <Descriptions.Item label={t('dataScene.colFinishedAt')}>{formatBeijingTime(detail.snapshot_finished_at)}</Descriptions.Item>
              {detail.remark && <Descriptions.Item label={t('dataScene.colRemark')} span={2}>{detail.remark}</Descriptions.Item>}
              {detail.error_message && <Descriptions.Item label={t('dataScene.colError')} span={2}>{detail.error_message}</Descriptions.Item>}
            </Descriptions>
            <Tabs
              items={[
                {
                  key: 'items',
                  label: t('dataScene.tabSceneItems'),
                  children: (
                    <Table
                      size="small"
                      rowKey="id"
                      columns={itemColumns}
                      dataSource={detail.items}
                      pagination={false}
                      scroll={tableScroll(1320)}
                      locale={createTableLocale()}
                      loading={detailLoading}
                    />
                  ),
                },
                {
                  key: 'jobs',
                  label: t('dataScene.tabRestoreJobs'),
                  children: (
                    <Table
                      size="small"
                      rowKey="id"
                      columns={jobColumns}
                      dataSource={detail.jobs}
                      pagination={false}
                      scroll={tableScroll(850)}
                      locale={createTableLocale()}
                    />
                  ),
                },
              ]}
            />
          </Space>
        )}
      </DetailDrawer>

      <Modal
        title={t('dataScene.btnAddSceneTable')}
        open={addTablesOpen}
        onCancel={() => setAddTablesOpen(false)}
        onOk={handleAddSceneTables}
        okText={t('dataScene.okAddToScene')}
        cancelText={t('dataScene.btnCancel')}
        confirmLoading={addTablesLoading}
        okButtonProps={{ disabled: !addTableIds.length }}
        width={620}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message={t('dataScene.addTablesAlert')}
          />
          <Select
            mode="multiple"
            showSearch
            allowClear
            loading={addTablesLoading}
            value={addTableIds}
            onChange={setAddTableIds}
            optionFilterProp="label"
            placeholder={t('dataScene.addTablesPlaceholder')}
            style={{ width: '100%' }}
            options={addableDetailTables.map(table => ({
              value: table.id,
              label: table.table_alias ? `${table.table_alias}（${table.table_name}）` : table.table_name,
            }))}
          />
          {!addableDetailTables.length && !addTablesLoading && (
            <Alert type="warning" showIcon message={t('dataScene.noAddableTables')} />
          )}
        </Space>
      </Modal>

      <DetailDrawer
        title={editorItem ? t('dataScene.editCopyTitleWithName', { name: editorItem.table_alias || editorItem.table_name }) : t('dataScene.editCopyTitle')}
        subtitle={t('dataScene.editCopySubtitle')}
        open={editorOpen}
        onClose={() => setEditorOpen(false)}
        width={WIDE_DETAIL_DRAWER_WIDTH}
        actions={(
          <Space>
            <Button
              type="primary"
              onClick={handleSaveEditor}
	              loading={editorLoading}
	              disabled={!Object.keys(editorChanges).length || !canEditSceneItem(editorItem)}
	            >
              {t('dataScene.btnSaveChanges')}
            </Button>
            <Button onClick={() => detail && editorItem && fetchEditorData(detail.id, editorItem.id)}>
              {t('dataScene.btnRefresh')}
            </Button>
          </Space>
        )}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message={t('dataScene.editCopyAlert')}
          />
          <Space>
            <Input.Search
              allowClear
              placeholder={t('dataScene.searchCopyPlaceholder')}
              value={editorKeyword}
              onChange={event => setEditorKeyword(event.target.value)}
              onSearch={() => detail && editorItem && fetchEditorData(detail.id, editorItem.id, 1, editorPageSize)}
              style={{ width: 260 }}
            />
            <Button
              onClick={openBulkDateAdjust}
              disabled={!dateEditableColumns.length || editorLoading}
            >
              {t('dataScene.btnBulkAdjustDate')}
            </Button>
          </Space>
          <Table
            rowKey={makeRowKey}
            size="small"
            columns={editorTableColumns}
            dataSource={editorRows}
            loading={editorLoading}
            scroll={tableScroll(Math.max(900, editorTableColumns.length * 180), 520)}
            locale={createTableLocale()}
            pagination={createStandardPagination({
              current: editorPage,
              pageSize: editorPageSize,
              total: editorTotal,
              onChange: (nextPage, nextPageSize) => {
                if (detail && editorItem) fetchEditorData(detail.id, editorItem.id, nextPage, nextPageSize);
              },
            })}
          />
        </Space>
      </DetailDrawer>

      <Modal
        title={t('dataScene.bulkDateModalTitle')}
        open={bulkDateOpen}
        onCancel={() => setBulkDateOpen(false)}
        onOk={() => bulkDateForm.submit()}
        confirmLoading={bulkDateLoading}
        okText={t('dataScene.okExecuteAdjust')}
        width={560}
      >
        <Form
          form={bulkDateForm}
          layout="vertical"
          onFinish={handleBulkDateAdjust}
        >
          <Form.Item name="field_name" label={t('dataScene.colField')} rules={[{ required: true, message: t('dataScene.fieldRequired') }]}>
            <Select
              options={dateEditableColumns.map(column => ({
                value: column.field_name,
                label: column.field_alias ? `${column.field_alias}（${column.field_name}）` : column.field_name,
              }))}
            />
          </Form.Item>
          <Form.Item name="rule_type" label={t('dataScene.colRule')} rules={[{ required: true, message: t('dataScene.ruleRequired') }]}>
            <Radio.Group>
              <Radio.Button value="shift_by_apply_date">{t('dataScene.ruleShiftByApplyDate')}</Radio.Button>
              <Radio.Button value="set_apply_date">{t('dataScene.ruleSetApplyDate')}</Radio.Button>
            </Radio.Group>
          </Form.Item>
          <Space style={{ width: '100%' }} size={12}>
            <Form.Item name="baseline_date" label={t('dataScene.colBaselineDate')} style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} placeholder={detail?.baseline_date || t('dataScene.defaultSceneBaselineDate')} />
            </Form.Item>
            <Form.Item name="apply_date" label={t('dataScene.applyDateLabel')} style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} placeholder={t('dataScene.defaultToday')} />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12}>
            <Form.Item name="offset_days" label={t('dataScene.colOffsetDays')} style={{ flex: 1 }}>
              <InputNumber style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="preserve_time" label={t('dataScene.colPreserveTime')} valuePropName="checked" style={{ flex: 1 }}>
              <Switch />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      <DetailDrawer
        title={t('dataScene.dateRulesTitle')}
        subtitle={t('dataScene.dateRulesSubtitle')}
        open={rulesOpen}
        onClose={() => setRulesOpen(false)}
        width={DETAIL_DRAWER_WIDTH}
        actions={(
	          <Button type="primary" loading={rulesLoading} disabled={!canEditScene} onClick={handleSaveRules}>
	            {t('dataScene.btnSaveRules')}
	          </Button>
        )}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message={t('dataScene.dateRulesAlert')}
          />
          <Space>
	            <Button
	              disabled={!canEditScene}
	              onClick={async () => {
                if (!detail) return;
                setRulesLoading(true);
                try {
                  const res = await suggestSceneDateRules(detail.id);
                  setDateRules(res.data.items);
                  setSelectedRuleKeys([]);
                  message.success(t('dataScene.regenRulesSuccess'));
                } finally {
                  setRulesLoading(false);
                }
              }}
            >
              {t('dataScene.btnReidentifyDateFields')}
            </Button>
	            <Button disabled={!canEditScene} onClick={enableBusinessDateRules}>
	              {t('dataScene.btnEnableBusinessDate')}
	            </Button>
	            <Button disabled={!canEditScene} onClick={disableAuditDateRules}>
	              {t('dataScene.btnDisableAuditFields')}
	            </Button>
          </Space>
          <BatchActionBar
            selectedCount={selectedRuleKeys.length}
            label={t('dataScene.selectedRulesCount', { count: selectedRuleKeys.length })}
            clearText={t('dataScene.clearSelection')}
            onClear={() => setSelectedRuleKeys([])}
            actions={(
	              <Button size="small" disabled={!canEditScene} onClick={applyBulkRuleToSelected}>
	                {t('dataScene.btnApplyToSelected')}
	              </Button>
            )}
          />
          <Space wrap>
            <Text>{t('dataScene.bulkRuleLabel')}</Text>
            <Select
              size="small"
              value={bulkRuleType}
              style={{ width: 150 }}
              onChange={value => setBulkRuleType(value as DateRuleType)}
              options={[
                { value: 'shift_by_apply_date', label: t('dataScene.ruleShiftByApplyDate') },
                { value: 'set_apply_date', label: t('dataScene.ruleSetApplyDate') },
                { value: 'keep', label: t('dataScene.ruleKeep') },
              ]}
            />
            <InputNumber
              size="small"
              value={bulkRuleOffsetDays}
              style={{ width: 100 }}
              onChange={value => setBulkRuleOffsetDays(Number(value || 0))}
            />
            <Switch
              size="small"
              checked={bulkRulePreserveTime}
              onChange={setBulkRulePreserveTime}
            />
            <Text type="secondary">{t('dataScene.colPreserveTime')}</Text>
            <Button onClick={applyBulkRuleToEnabled}>
              {t('dataScene.btnApplyToEnabled')}
            </Button>
          </Space>
          <Table
            rowKey={(record) => `${record.scene_item_id}-${record.field_name}`}
            size="small"
            columns={dateRuleColumns}
            dataSource={dateRules}
            loading={rulesLoading}
            rowSelection={{
              selectedRowKeys: selectedRuleKeys,
              onChange: keys => setSelectedRuleKeys(keys.map(String)),
            }}
            pagination={false}
            scroll={tableScroll(1010, 560)}
            locale={createTableLocale()}
          />
        </Space>
      </DetailDrawer>
    </>
  );
}
