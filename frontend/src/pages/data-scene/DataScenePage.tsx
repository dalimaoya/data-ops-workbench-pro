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

const statusText: Record<string, string> = {
  creating: '创建中',
  ready: '可用',
  partial: '部分成功',
  failed: '失败',
  restored: '已恢复',
  archived: '已归档',
  running: '执行中',
  success: '成功',
};

function renderStatus(status: string) {
  return <Tag color={statusColor[status] || 'default'}>{statusText[status] || status}</Tag>;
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
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '加载场景版本失败');
    } finally {
      setLoading(false);
    }
  }, [datasourceId, keyword, page, pageSize, projectId, status]);

  useEffect(() => {
    fetchDatasources().catch(() => message.error('加载数据源失败'));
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
    fetchTables(value).catch(() => message.error('加载纳管表失败'));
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
      message.warning('请先选择项目');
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
      message.success('场景版本创建成功');
      setCreateOpen(false);
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '创建场景版本失败');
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
      message.error('加载场景详情失败');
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
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '加载可新增纳管表失败');
    } finally {
      setAddTablesLoading(false);
    }
  };

  const handleAddSceneTables = async () => {
    if (!detail) return;
    if (!addTableIds.length) {
      message.info('请选择要新增到场景版本的纳管表');
      return;
    }
    setAddTablesLoading(true);
    try {
      const res = await addDataSceneTables(detail.id, { table_config_ids: addTableIds });
      setDetail(res.data);
      setAddTablesOpen(false);
      setAddTableIds([]);
      message.success(`已新增 ${addTableIds.length} 张场景表`);
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '新增场景表失败');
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
      message.success('已移除场景表');
      fetchData();
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '移除场景表失败');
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
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '加载场景副本失败');
    } finally {
      setEditorLoading(false);
    }
  }, [editorKeyword, editorPage, editorPageSize]);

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
      message.info('没有需要保存的变更');
      return;
    }
    setEditorLoading(true);
    try {
      const res = await updateSceneItemData(detail.id, editorItem.id, changes);
      message.success(`已保存 ${res.data.updated} 行`);
      fetchEditorData(detail.id, editorItem.id);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '保存场景副本失败');
    } finally {
      setEditorLoading(false);
    }
  };

  const dateEditableColumns = editorColumns.filter(column => !!column.is_editable && !column.is_primary_key && isDateLikeColumn(column));

  const openBulkDateAdjust = () => {
    if (!dateEditableColumns.length) {
      message.info('当前副本表没有可批量调整的日期时间字段');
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
      message.success(`批量调整完成：更新 ${res.data.updated_row_count} 行，跳过 ${res.data.skipped_row_count} 行`);
      setBulkDateOpen(false);
      fetchEditorData(detail.id, editorItem.id);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '批量调整日期失败');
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
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '加载日期规则失败');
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
    message.success('已启用业务日期字段');
  };

  const disableAuditDateRules = () => {
    applyRulePatch(isAuditDateRule, {
      enabled: 0,
      rule_type: 'keep',
      offset_days: 0,
    });
    message.success('已停用疑似审计字段');
  };

  const applyBulkRuleToSelected = () => {
    if (!selectedRuleKeys.length) {
      message.info('请先选择要套用的日期规则');
      return;
    }
    const selected = new Set(selectedRuleKeys);
    applyRulePatch(rule => selected.has(dateRuleRowKey(rule)), {
      enabled: bulkRuleType === 'keep' ? 0 : 1,
      rule_type: bulkRuleType,
      offset_days: bulkRuleOffsetDays,
      preserve_time: bulkRulePreserveTime ? 1 : 0,
    });
    message.success(`已套用到 ${selectedRuleKeys.length} 条规则`);
  };

  const applyBulkRuleToEnabled = () => {
    applyRulePatch(rule => !!rule.enabled, {
      rule_type: bulkRuleType,
      offset_days: bulkRuleOffsetDays,
      preserve_time: bulkRulePreserveTime ? 1 : 0,
    });
    message.success('已套用到全部已启用规则');
  };

  const handleSaveRules = async () => {
    if (!detail) return;
    setRulesLoading(true);
    try {
      const res = await saveSceneDateRules(detail.id, dateRules);
      message.success(`已保存 ${res.data.saved} 条日期规则`);
      setRulesOpen(false);
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '保存日期规则失败');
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
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '生成恢复预演失败');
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
      message.warning('预演存在阻断风险，请先处理后再恢复');
      return;
    }
    setRestoreLoading(true);
    try {
      const res = await restoreDataScene(previewRecord.id, {
        source_type: previewSourceType,
        confirm: true,
        apply_date: previewSourceType === 'scene' ? previewApplyDate : undefined,
      });
      const resultText = `恢复完成：${res.data.restored_table_count} 张表，${res.data.restored_row_count} 行，批次 ${res.data.apply_batch_no}`;
      const firstWritebackBatch = res.data.writeback_batches?.[0];
      const openResultModal = res.data.status === 'partial' || res.data.warnings?.length ? Modal.warning : Modal.success;
      openResultModal({
        title: resultText,
        width: 560,
        okText: '关闭',
        content: (
          <ExecutionResultContent
            status={res.data.status === 'partial' || res.data.warnings?.length ? 'warning' : 'success'}
            message={res.data.status === 'partial' || res.data.warnings?.length ? '恢复已完成，但存在告警' : '场景数据已恢复到真实业务表'}
            description={res.data.warnings?.[0]}
            items={[
              { label: '场景', value: res.data.scene_no },
              { label: '恢复批次', value: res.data.apply_batch_no },
              { label: '回写批次数', value: `${res.data.writeback_batches?.length || 0} 个` },
              { label: '自动备份数', value: `${res.data.pre_backups?.length || 0} 个` },
              { label: '恢复范围', value: `${res.data.restored_table_count} 张表 / ${res.data.restored_row_count} 行` },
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
        message.warning('恢复存在告警，已生成审计记录');
      } else {
        message.success('恢复完成，已生成审计记录');
      }
      setPreviewOpen(false);
      fetchData();
      if (detail?.id === previewRecord.id) {
        const detailRes = await getDataScene(previewRecord.id);
        setDetail(detailRes.data);
      }
    } catch (err: unknown) {
      message.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '恢复场景版本失败');
    } finally {
      setRestoreLoading(false);
    }
  };

  const columns: ColumnsType<DataScene> = [
    { title: '场景编号', dataIndex: 'scene_no', width: 190 },
    { title: '场景名称', dataIndex: 'scene_name', width: 180 },
    { title: '数据源', dataIndex: 'datasource_name', width: 150 },
    {
      title: '范围',
      dataIndex: 'scope_type',
      width: 110,
      render: value => value === 'all_managed' ? '全部纳管表' : '指定表',
    },
    { title: '状态', dataIndex: 'status', width: 100, render: renderStatus },
    { title: '基准日期', dataIndex: 'baseline_date', width: 120 },
    { title: '表数', dataIndex: 'table_count', width: 80 },
    { title: '行数', dataIndex: 'total_row_count', width: 100 },
    { title: '创建人', dataIndex: 'operator_user', width: 100 },
    { title: '创建时间', dataIndex: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: '操作',
      fixed: 'right',
      width: 180,
      render: (_, record) => (
        <Space>
          <Button type="link" size="small" icon={<EyeOutlined />} onClick={() => openDetail(record)}>
            详情
          </Button>
          <Button
            type="link"
            size="small"
            danger
	            icon={<PlayCircleOutlined />}
	            loading={restoreLoading}
	            disabled={!['ready', 'partial', 'restored'].includes(record.status) || !canRestoreScene(record)}
	            title={!canRestoreScene(record) ? '无场景恢复权限' : undefined}
	            onClick={() => openRestorePreview(record)}
	          >
            恢复
          </Button>
        </Space>
      ),
    },
  ];

  const itemColumns: ColumnsType<DataSceneItem> = [
    {
      title: '表名',
      dataIndex: 'table_name',
      width: 190,
      render: (value, record) => record.table_alias ? `${record.table_alias}（${value}）` : value,
    },
    { title: '状态', dataIndex: 'copy_status', width: 90, render: renderStatus },
    { title: '行数', dataIndex: 'record_count', width: 90 },
    { title: '快照表', dataIndex: 'snapshot_table_name', width: 220 },
    { title: '场景副本表', dataIndex: 'scene_table_name', width: 220 },
    {
      title: '结构',
      width: 90,
      render: (_, record) => record.structure_hash === record.current_structure_hash
        ? <Tag color="green">一致</Tag>
        : <Tag color="orange">变化</Tag>,
    },
    { title: '错误', dataIndex: 'error_message', width: 220 },
    {
      title: '操作',
      fixed: 'right',
      width: 190,
      render: (_, record) => (
        <Space size={4}>
	          <Button type="link" size="small" disabled={record.copy_status !== 'success' || !canEditSceneItem(record)} onClick={() => openEditor(record)}>
	            编辑副本
	          </Button>
          <Popconfirm
            title="移除场景表"
            description="会删除该表的快照表、场景副本表和日期规则。"
            okText="移除"
            cancelText="取消"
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
              移除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const jobColumns: ColumnsType<DataSceneJob> = [
    { title: '批次号', dataIndex: 'apply_batch_no', width: 210 },
    { title: '状态', dataIndex: 'status', width: 90, render: renderStatus },
    { title: '来源', dataIndex: 'source_type', width: 90, render: value => value === 'scene' ? '场景副本' : '原始快照' },
    { title: '表数', dataIndex: 'table_count', width: 80 },
    { title: '行数', dataIndex: 'total_row_count', width: 90 },
    { title: '操作人', dataIndex: 'operator_user', width: 100 },
    { title: '完成时间', dataIndex: 'finished_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: '操作',
      fixed: 'right',
      width: 130,
      render: (_, record) => (
        <Button
          type="link"
          size="small"
          onClick={() => navigate(`/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(record.apply_batch_no)}`)}
        >
          查看回写日志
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
      title: '表',
      width: 180,
      render: (_, record) => record.table_alias ? `${record.table_alias}（${record.table_name}）` : record.table_name,
    },
    {
      title: '字段',
      width: 180,
      render: (_, record) => record.field_alias ? `${record.field_alias}（${record.field_name}）` : record.field_name,
    },
    {
      title: '启用',
      width: 80,
      render: (_, record, idx) => (
        <Switch size="small" checked={!!record.enabled} onChange={checked => patchRule(idx, { enabled: checked ? 1 : 0 })} />
      ),
    },
    {
      title: '规则',
      width: 190,
      render: (_, record, idx) => (
        <Select
          size="small"
          value={record.rule_type}
          style={{ width: 170 }}
          onChange={value => patchRule(idx, { rule_type: value })}
          options={[
            { value: 'shift_by_apply_date', label: '按启用日平移' },
            { value: 'set_apply_date', label: '设为启用日' },
            { value: 'keep', label: '保持不变' },
          ]}
        />
      ),
    },
    {
      title: '偏移天数',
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
      title: '保留时分秒',
      width: 110,
      render: (_, record, idx) => (
        <Switch size="small" checked={!!record.preserve_time} onChange={checked => patchRule(idx, { preserve_time: checked ? 1 : 0 })} />
      ),
    },
    { title: '说明', dataIndex: 'remark', width: 220 },
  ];

  const previewColumns: ColumnsType<SceneRestorePreviewItem> = [
    {
      title: '表',
      dataIndex: 'table_name',
      width: 190,
      render: (value, record) => record.table_alias ? `${record.table_alias}（${value}）` : value,
    },
    {
      title: '结构',
      dataIndex: 'structure_status',
      width: 90,
      render: value => {
        if (value === 'same') return <Tag color="green">一致</Tag>;
        if (value === 'changed') return <Tag color="orange">变化</Tag>;
        return <Tag color="red">缺配置</Tag>;
      },
    },
    { title: '当前行数', dataIndex: 'source_row_count', width: 100 },
    { title: '恢复后行数', dataIndex: 'restore_row_count', width: 110 },
    {
      title: '日期规则',
      width: 100,
      render: (_, record) => record.enabled_date_rule_count ? `${record.enabled_date_rule_count} 条` : '-',
    },
    {
      title: '日期样例',
      width: 330,
      render: (_, record) => record.date_rule_samples.length ? (
        <Space direction="vertical" size={2}>
          {record.date_rule_samples.slice(0, 3).map((sample, idx) => (
            <Text code key={`${sample.field_name}-${idx}`}>
              {sample.field_alias || sample.field_name}: {String(sample.old_value ?? '')} =&gt; {String(sample.new_value ?? '')}
            </Text>
          ))}
          {record.date_rule_samples.length > 3 && <Text type="secondary">还有 {record.date_rule_samples.length - 3} 条样例</Text>}
        </Space>
      ) : '-',
    },
    {
      title: '提示',
      width: 260,
      render: (_, record) => {
        const messages = [...record.blocking_warnings, ...record.warnings];
        if (!messages.length) return <Tag color="green">可恢复</Tag>;
        return (
          <Space direction="vertical" size={2}>
            {messages.slice(0, 2).map(text => <Text type="warning" key={text}>{text}</Text>)}
            {messages.length > 2 && <Text type="secondary">还有 {messages.length - 2} 条提示</Text>}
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
          <Button key="refresh" icon={<ReloadOutlined />} onClick={fetchData}>刷新</Button>,
          <Button key="create" type="primary" icon={<PlusOutlined />} onClick={openCreate}>创建场景版本</Button>,
        ]}
      />

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="已支持指定/全部纳管表定版、场景副本编辑、日期时间规则和恢复预演。恢复执行前会先生成影响范围，确认后再覆盖真实表。"
      />

      <PageToolbar>
        <Select
          allowClear
          placeholder="数据源"
          style={{ width: 220 }}
          value={datasourceId}
          onChange={value => { setDatasourceId(value); setPage(1); }}
          options={datasources.map(ds => ({ value: ds.id, label: ds.datasource_name }))}
        />
        <Select
          allowClear
          placeholder="状态"
          style={{ width: 150 }}
          value={status}
          onChange={value => { setStatus(value); setPage(1); }}
          options={[
            { value: 'ready', label: '可用' },
            { value: 'partial', label: '部分成功' },
            { value: 'restored', label: '已恢复' },
            { value: 'failed', label: '失败' },
          ]}
        />
        <Input.Search
          allowClear
          placeholder="搜索场景名称/编号"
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
          showTotal: count => `共 ${count} 条`,
          onChange: (nextPage, nextPageSize) => {
            setPage(nextPage);
            setPageSize(nextPageSize);
          },
        })}
      />

      <Modal
        title="创建场景版本"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createLoading}
        okText="开始定版"
        width={680}
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ scope_type: 'selected' }}
          onFinish={handleCreate}
        >
          <Form.Item name="scene_name" label="场景名称" rules={[{ required: true, message: '请输入场景名称' }]}>
            <Input placeholder="例如：2026年6月政企平台接待演示数据" maxLength={128} />
          </Form.Item>
          <Form.Item name="datasource_id" label="数据源" rules={[{ required: true, message: '请选择数据源' }]}>
            <Select
              placeholder="请选择数据源"
              options={datasources.map(ds => ({ value: ds.id, label: ds.datasource_name }))}
              onChange={handleDatasourceChange}
            />
          </Form.Item>
          <Form.Item name="scope_type" label="定版范围">
            <Radio.Group onChange={event => setScopeType(event.target.value)}>
              <Radio.Button value="selected">指定纳管表</Radio.Button>
              <Radio.Button value="all_managed">全部纳管表</Radio.Button>
            </Radio.Group>
          </Form.Item>
          {scopeType === 'selected' && (
            <Form.Item
              name="table_config_ids"
              label="纳管表"
              rules={[{ required: true, message: '请选择至少一张纳管表' }]}
            >
              <Select
                mode="multiple"
                placeholder={selectedCreateDs ? '请选择纳管表' : '请先选择数据源'}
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
              message={`将定版当前数据源下全部已启用纳管表${tables.length ? `（${tables.length} 张）` : ''}`}
            />
          )}
          <Form.Item name="baseline_date" label="基准日期">
            <DatePicker style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={3} maxLength={500} placeholder="记录接待场景、数据口径或使用说明" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="恢复预演"
        open={previewOpen}
        onCancel={() => setPreviewOpen(false)}
        onOk={handleConfirmRestore}
        okText="确认恢复到真实表"
        cancelText="取消"
        width={1040}
        confirmLoading={restoreLoading}
        okButtonProps={{ danger: true, disabled: !previewData?.can_restore || previewLoading || !canRestoreScene(previewRecord) }}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="预演只读取当前真实表和场景副本，不会写入业务数据。确认恢复时会先自动备份真实表，再用场景副本覆盖。"
          />
          <Space wrap>
            <Text>恢复来源</Text>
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
              <Radio.Button value="scene">场景副本</Radio.Button>
              <Radio.Button value="snapshot">原始快照</Radio.Button>
            </Radio.Group>
            <Text>启用日期</Text>
            <DatePicker
              style={{ width: 220 }}
              placeholder="默认今天"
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
              重新预演
            </Button>
          </Space>
          {previewData && (
            <DangerConfirmContent
              message="确认后会用场景数据覆盖真实业务表"
              description="恢复动作会先自动备份真实表，再按当前预演结果执行覆盖。"
              items={[
                { label: '场景', value: previewData.scene_name },
                { label: '恢复来源', value: previewData.source_type === 'scene' ? '场景副本' : '原始快照' },
                { label: '启用日期', value: previewData.apply_date },
                { label: '影响范围', value: `${previewData.table_count} 张表 / ${previewData.total_restore_rows} 行` },
              ]}
              warnings={[
                `将应用 ${previewData.enabled_date_rule_count} 条日期规则，请确认参观接待数据口径正确。`,
                '执行结果会写入日志审计，可按恢复批次追踪和回退。',
              ]}
            />
          )}
          {previewData && (
            <Descriptions bordered size="small" column={3}>
              <Descriptions.Item label="场景">{previewData.scene_name}</Descriptions.Item>
              <Descriptions.Item label="恢复来源">{previewData.source_type === 'scene' ? '场景副本' : '原始快照'}</Descriptions.Item>
              <Descriptions.Item label="基准日期">{previewData.baseline_date || '-'}</Descriptions.Item>
              <Descriptions.Item label="启用日期">{previewData.apply_date}</Descriptions.Item>
              <Descriptions.Item label="表数">{previewData.table_count}</Descriptions.Item>
              <Descriptions.Item label="当前总行数">{previewData.total_source_rows}</Descriptions.Item>
              <Descriptions.Item label="恢复后总行数">{previewData.total_restore_rows}</Descriptions.Item>
              <Descriptions.Item label="日期规则">{previewData.enabled_date_rule_count} 条</Descriptions.Item>
              <Descriptions.Item label="预演结论" span={2}>
                {previewData.can_restore ? <Tag color="green">可恢复</Tag> : <Tag color="red">需处理风险</Tag>}
              </Descriptions.Item>
            </Descriptions>
          )}
          {!!previewData?.blocking_warnings.length && (
            <Alert
              type="error"
              showIcon
              message="存在阻断风险"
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
              message="需要关注的提示"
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
        title={detail ? `场景详情：${detail.scene_name}` : '场景详情'}
        subtitle="查看场景定版范围、场景副本表和恢复记录"
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        width={DETAIL_DRAWER_WIDTH}
        actions={detail && (
          <Space>
	            <Button icon={<PlusOutlined />} disabled={!['ready', 'partial', 'restored'].includes(detail.status) || !canEditScene} onClick={openAddSceneTables}>
	              新增场景表
	            </Button>
	            <Button type="primary" disabled={!canEditScene} onClick={openRules}>配置日期规则</Button>
	            <Button danger icon={<PlayCircleOutlined />} disabled={!['ready', 'partial', 'restored'].includes(detail.status) || !canRestoreScene(detail)} onClick={() => openRestorePreview(detail)}>
	              恢复到真实表
	            </Button>
          </Space>
        )}
      >
        {detail && (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="场景编号">{detail.scene_no}</Descriptions.Item>
              <Descriptions.Item label="状态">{renderStatus(detail.status)}</Descriptions.Item>
              <Descriptions.Item label="数据源">{detail.datasource_name}</Descriptions.Item>
              <Descriptions.Item label="范围">{detail.scope_type === 'all_managed' ? '全部纳管表' : '指定表'}</Descriptions.Item>
              <Descriptions.Item label="基准日期">{detail.baseline_date || '-'}</Descriptions.Item>
              <Descriptions.Item label="创建人">{detail.operator_user}</Descriptions.Item>
              <Descriptions.Item label="表数">{detail.table_count}</Descriptions.Item>
              <Descriptions.Item label="行数">{detail.total_row_count}</Descriptions.Item>
              <Descriptions.Item label="创建时间">{formatBeijingTime(detail.created_at)}</Descriptions.Item>
              <Descriptions.Item label="完成时间">{formatBeijingTime(detail.snapshot_finished_at)}</Descriptions.Item>
              {detail.remark && <Descriptions.Item label="备注" span={2}>{detail.remark}</Descriptions.Item>}
              {detail.error_message && <Descriptions.Item label="错误" span={2}>{detail.error_message}</Descriptions.Item>}
            </Descriptions>
            <Tabs
              items={[
                {
                  key: 'items',
                  label: '场景表明细',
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
                  label: '恢复记录',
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
        title="新增场景表"
        open={addTablesOpen}
        onCancel={() => setAddTablesOpen(false)}
        onOk={handleAddSceneTables}
        okText="新增到场景版本"
        cancelText="取消"
        confirmLoading={addTablesLoading}
        okButtonProps={{ disabled: !addTableIds.length }}
        width={620}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="新增后系统会复制真实表生成新的快照表和场景副本表，不会直接修改真实业务表。"
          />
          <Select
            mode="multiple"
            showSearch
            allowClear
            loading={addTablesLoading}
            value={addTableIds}
            onChange={setAddTableIds}
            optionFilterProp="label"
            placeholder="请选择要加入当前场景版本的纳管表"
            style={{ width: '100%' }}
            options={addableDetailTables.map(table => ({
              value: table.id,
              label: table.table_alias ? `${table.table_alias}（${table.table_name}）` : table.table_name,
            }))}
          />
          {!addableDetailTables.length && !addTablesLoading && (
            <Alert type="warning" showIcon message="当前数据源下没有可新增的启用纳管表" />
          )}
        </Space>
      </Modal>

      <DetailDrawer
        title={editorItem ? `编辑场景副本：${editorItem.table_alias || editorItem.table_name}` : '编辑场景副本'}
        subtitle="只编辑场景副本表，恢复场景版本时才会覆盖真实表"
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
              保存变更
            </Button>
            <Button onClick={() => detail && editorItem && fetchEditorData(detail.id, editorItem.id)}>
              刷新
            </Button>
          </Space>
        )}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="这里编辑的是场景副本表，不会直接影响真实业务表。点击恢复场景版本时，副本数据才会覆盖真实表。"
          />
          <Space>
            <Input.Search
              allowClear
              placeholder="搜索副本数据"
              value={editorKeyword}
              onChange={event => setEditorKeyword(event.target.value)}
              onSearch={() => detail && editorItem && fetchEditorData(detail.id, editorItem.id, 1, editorPageSize)}
              style={{ width: 260 }}
            />
            <Button
              onClick={openBulkDateAdjust}
              disabled={!dateEditableColumns.length || editorLoading}
            >
              批量调整日期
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
        title="批量调整日期字段"
        open={bulkDateOpen}
        onCancel={() => setBulkDateOpen(false)}
        onOk={() => bulkDateForm.submit()}
        confirmLoading={bulkDateLoading}
        okText="执行调整"
        width={560}
      >
        <Form
          form={bulkDateForm}
          layout="vertical"
          onFinish={handleBulkDateAdjust}
        >
          <Form.Item name="field_name" label="字段" rules={[{ required: true, message: '请选择字段' }]}>
            <Select
              options={dateEditableColumns.map(column => ({
                value: column.field_name,
                label: column.field_alias ? `${column.field_alias}（${column.field_name}）` : column.field_name,
              }))}
            />
          </Form.Item>
          <Form.Item name="rule_type" label="规则" rules={[{ required: true, message: '请选择规则' }]}>
            <Radio.Group>
              <Radio.Button value="shift_by_apply_date">按启用日平移</Radio.Button>
              <Radio.Button value="set_apply_date">设为启用日</Radio.Button>
            </Radio.Group>
          </Form.Item>
          <Space style={{ width: '100%' }} size={12}>
            <Form.Item name="baseline_date" label="基准日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} placeholder={detail?.baseline_date || '默认场景基准日期'} />
            </Form.Item>
            <Form.Item name="apply_date" label="启用日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} placeholder="默认今天" />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12}>
            <Form.Item name="offset_days" label="偏移天数" style={{ flex: 1 }}>
              <InputNumber style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="preserve_time" label="保留时分秒" valuePropName="checked" style={{ flex: 1 }}>
              <Switch />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      <DetailDrawer
        title="日期时间规则"
        subtitle="启用场景时按这里的规则批量调整日期时间字段"
        open={rulesOpen}
        onClose={() => setRulesOpen(false)}
        width={DETAIL_DRAWER_WIDTH}
        actions={(
	          <Button type="primary" loading={rulesLoading} disabled={!canEditScene} onClick={handleSaveRules}>
	            保存规则
	          </Button>
        )}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="启用场景时，系统会先复制场景副本到真实表，再按这里的规则批量调整日期时间字段。默认会跳过疑似创建/更新时间字段。"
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
                  message.success('已重新生成规则建议');
                } finally {
                  setRulesLoading(false);
                }
              }}
            >
              重新识别日期字段
            </Button>
	            <Button disabled={!canEditScene} onClick={enableBusinessDateRules}>
	              启用业务日期
	            </Button>
	            <Button disabled={!canEditScene} onClick={disableAuditDateRules}>
	              停用审计字段
	            </Button>
          </Space>
          <BatchActionBar
            selectedCount={selectedRuleKeys.length}
            label={`已选择 ${selectedRuleKeys.length} 条规则`}
            clearText="取消选择"
            onClear={() => setSelectedRuleKeys([])}
            actions={(
	              <Button size="small" disabled={!canEditScene} onClick={applyBulkRuleToSelected}>
	                套用到已选
	              </Button>
            )}
          />
          <Space wrap>
            <Text>批量规则</Text>
            <Select
              size="small"
              value={bulkRuleType}
              style={{ width: 150 }}
              onChange={value => setBulkRuleType(value as DateRuleType)}
              options={[
                { value: 'shift_by_apply_date', label: '按启用日平移' },
                { value: 'set_apply_date', label: '设为启用日' },
                { value: 'keep', label: '保持不变' },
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
            <Text type="secondary">保留时分秒</Text>
            <Button onClick={applyBulkRuleToEnabled}>
              套用到已启用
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
