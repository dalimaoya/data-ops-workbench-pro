import { useState, useEffect } from 'react';
import { Table, Card, Input, Button, Tag, Select, message } from 'antd';
import { SearchOutlined, ReloadOutlined, DownloadOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { listMaintenanceTables, batchExportTables } from '../../api/dataMaintenance';
import type { MaintenanceTable } from '../../api/dataMaintenance';
import { listDatasources, getDatasourceDatabases } from '../../api/datasource';
import { buildDatasourceOptions } from '../../utils/datasourceOptions';
import { useDatasourceOnline } from '../../context/DatasourceOnlineContext';
import type { Datasource } from '../../api/datasource';
import { useTranslation } from 'react-i18next';
import { findFirstHealthyDs } from '../../utils/datasourceHelper';
import { getPreferredDatabase } from '../../utils/databaseOptions';
import { readTableScope, saveTableScope } from '../../utils/tableScopePersist';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import BatchActionBar from '../../components/BatchActionBar';
import { useProjectContext } from '../../context/ProjectContext';
import { buildProjectScopedEmptyText } from '../../utils/projectScopeFeedback';
import {
  ACTION_COLUMN_WIDTH,
  TIME_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
} from '../../utils/tableUi';

export default function MaintenanceList() {
  const { t } = useTranslation();
  const { onlineStatus } = useDatasourceOnline();
  const {
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions,
  } = useProjectContext();
  const [data, setData] = useState<MaintenanceTable[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [datasourceId, setDatasourceId] = useState<number | undefined>(undefined);
  const [datasources, setDatasources] = useState<Datasource[]>([]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [selectedRowKeys, setSelectedRowKeys] = useState<number[]>([]);
  const [batchExporting, setBatchExporting] = useState(false);
  const [databases, setDatabases] = useState<string[]>([]);
  const [databaseLoading, setDatabaseLoading] = useState(false);
  const [dbName, setDbName] = useState<string | undefined>(undefined);
  const navigate = useNavigate();
  const canExportTable = (record: MaintenanceTable) => Boolean(record.effective_actions?.includes('export'));
  const emptyText = buildProjectScopedEmptyText({
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions,
    fallbackText: t('common.noData'),
    noPermissionText: '当前账号在此项目/目录暂无数据维护可见授权，可联系管理员在“项目权限”中授予查看、导入、导出、编辑或回写等动作。',
  });

  useEffect(() => {
    if (!projectId) return;
    setDatasourceId(undefined);
    setDbName(undefined);
    setDatabases([]);
    setDatasources([]);
    setSelectedRowKeys([]);
    setPage(1);
    listDatasources({ page_size: 100, project_id: projectId }).then(r => {
      const list = r.data || [];
      setDatasources(list);
      // 优先恢复本项目上次选中的数据源；无有效记录时再默认选第1个连接正常的
      if (list.length > 0) {
        const saved = readTableScope(projectId);
        const restored = saved.datasourceId && list.some((d: Datasource) => d.id === saved.datasourceId)
          ? saved.datasourceId
          : findFirstHealthyDs(list, onlineStatus)?.id;
        if (restored) {
          setDatabaseLoading(true);
          setDatasourceId(restored);
        }
      }
    }).catch(() => {});
  }, [projectId]);

  // Fetch databases when datasource changes
  useEffect(() => {
    setDatabases([]);
    setDbName(undefined);
    if (!datasourceId) {
      setDatabaseLoading(false);
      return;
    }

    const selectedDatasource = datasources.find(ds => ds.id === datasourceId);
    setDatabaseLoading(true);
    getDatasourceDatabases(datasourceId)
      .then(res => {
        const dbs = res.data.databases || [];
        setDatabases(dbs);
        const savedDb = readTableScope(projectId).dbName;
        setDbName(savedDb && dbs.includes(savedDb)
          ? savedDb
          : getPreferredDatabase(dbs, selectedDatasource?.database_name));
      })
      .catch(() => {
        setDatabases([]);
        setDbName(selectedDatasource?.database_name);
      })
      .finally(() => setDatabaseLoading(false));
  }, [datasourceId, datasources]);

  const fetchData = async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const res = await listMaintenanceTables({
        project_id: projectId,
        keyword: keyword || undefined,
        datasource_id: datasourceId,
        db_name: dbName || undefined,
        page,
        page_size: pageSize,
      });
      setData(res.data.items);
      setTotal(res.data.total);
    } catch {
      message.error(t('maintenance.getListFailed'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (projectId && datasourceId && !databaseLoading) fetchData();
  }, [page, pageSize, projectId, datasourceId, dbName, databaseLoading]);

  const handleSearch = () => { setPage(1); fetchData(); };

  const handleReset = () => {
    setKeyword('');
    setDatasourceId(undefined);
    setDbName(undefined);
    setPage(1);
    setTimeout(() => fetchData(), 0);
  };

  const handleBatchExport = async () => {
    if (selectedRowKeys.length === 0) {
      message.warning(t('maintenance.batchExportEmpty'));
      return;
    }
    const selectedRows = data.filter(item => selectedRowKeys.includes(item.id));
    if (selectedRows.some(item => !canExportTable(item))) {
      message.warning('已选择的表中包含无导出权限的表');
      return;
    }
    setBatchExporting(true);
    try {
      const res = await batchExportTables(selectedRowKeys);
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      const disposition = res.headers?.['content-disposition'];
      let filename = 'batch_export.zip';
      if (disposition) {
        const m = disposition.match(/filename\*?=(?:UTF-8'')?([^;\n]+)/i);
        if (m) filename = decodeURIComponent(m[1].replace(/"/g, ''));
      }
      a.download = filename;
      a.click();
      window.URL.revokeObjectURL(url);
      showBatchExportMessage(res.headers, selectedRowKeys.length);
      setSelectedRowKeys([]);
    } catch {
      message.error(t('maintenance.batchExportFailed'));
    } finally {
      setBatchExporting(false);
    }
  };

  const showBatchExportMessage = (headers: Record<string, any>, selectedCount: number) => {
    const status = headers?.['x-batch-export-status'];
    const success = Number(headers?.['x-batch-export-success-count'] ?? selectedCount);
    const failed = Number(headers?.['x-batch-export-error-count'] ?? 0);
    if (status === 'partial' || status === 'failed') {
      message.warning(t('maintenance.batchExportPartial', { success, failed }));
      return;
    }
    message.success(t('maintenance.batchExportSuccess', { count: selectedCount }));
  };

  const columns = [
    {
      title: t('maintenance.tableAlias'),
      dataIndex: 'table_alias',
      key: 'table_alias',
      width: 140,
      ellipsis: true,
      render: (v: string, r: MaintenanceTable) => v || r.table_name,
    },
    { title: t('common.datasource'), dataIndex: 'datasource_name', key: 'datasource_name', width: 140, ellipsis: true },
    { title: t('maintenance.dbSchema'), dataIndex: 'db_name', key: 'db_name', width: 120, ellipsis: true, render: (v: string, r: MaintenanceTable) => v || r.schema_name || '-' },
    { title: t('common.tableName'), dataIndex: 'table_name', key: 'table_name', width: 180, ellipsis: true },
    { title: t('maintenance.fieldCount'), dataIndex: 'field_count', key: 'field_count', width: 80 },
    { title: t('maintenance.configVersion'), dataIndex: 'config_version', key: 'config_version', width: 90, render: (v: number) => `v${v}` },
    {
      title: t('maintenance.structureStatus'),
      dataIndex: 'structure_check_status',
      key: 'structure_check_status',
      width: 110,
      render: (v: string) => {
        const map: Record<string, { color: string; text: string }> = {
          normal: { color: 'green', text: t('maintenance.structureNormal') },
          changed: { color: 'red', text: t('maintenance.structureChanged') },
          error: { color: 'orange', text: t('maintenance.structureError') },
        };
        const s = map[v] || { color: 'default', text: v || '-' };
        return <Tag color={s.color}>{s.text}</Tag>;
      },
    },
    { title: t('maintenance.updatedBy'), dataIndex: 'updated_by', key: 'updated_by', width: 80 },
    { title: t('maintenance.updatedAt'), dataIndex: 'updated_at', key: 'updated_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('common.operation'),
      key: 'action',
      fixed: 'right' as const,
      width: ACTION_COLUMN_WIDTH,
      render: (_: unknown, r: MaintenanceTable) => (
        <Button type="link" onClick={() => navigate(`/data-maintenance/browse/${r.id}`)}>
          {t('maintenance.enterMaintenance')}
        </Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader title={t('maintenance.title')} description={t('pageIntro.dataMaintenance')} />
      <Card>
      <PageToolbar>
        <Select
          placeholder={t('maintenance.selectDatasource')}
          allowClear
          value={datasourceId}
          onChange={(v) => {
            setDatabaseLoading(!!v);
            setDatasourceId(v);
            setDbName(undefined);
            setDatabases([]);
            saveTableScope(projectId, { datasourceId: v, dbName: undefined });
          }}
          style={{ width: 200 }}
          options={buildDatasourceOptions(datasources, onlineStatus)}
        />
        {datasourceId && databases.length > 0 && (
          <Select
            placeholder={t('tableConfig.selectDatabase')}
            allowClear
            showSearch
            value={dbName}
            onChange={(v) => { setDbName(v); saveTableScope(projectId, { dbName: v }); }}
            style={{ width: 180 }}
            options={databases.map(d => ({ label: d, value: d }))}
          />
        )}
        <Input
          placeholder={t('maintenance.searchPlaceholder')}
          prefix={<SearchOutlined />}
          value={keyword}
          onChange={e => setKeyword(e.target.value)}
          onPressEnter={handleSearch}
          style={{ width: 260 }}
          allowClear
        />
        <Button type="primary" icon={<SearchOutlined />} onClick={handleSearch}>
          {t('common.search')}
        </Button>
        <Button icon={<ReloadOutlined />} onClick={handleReset}>
          {t('common.reset')}
        </Button>
      </PageToolbar>
      <BatchActionBar
        selectedCount={selectedRowKeys.length}
        label={t('common.selectedCount', { count: selectedRowKeys.length })}
        clearText={t('common.clearSelection')}
        onClear={() => setSelectedRowKeys([])}
        actions={(
          <Button
            size="small"
            icon={<DownloadOutlined />}
            type="primary"
            loading={batchExporting}
            onClick={handleBatchExport}
          >
            {t('maintenance.batchExport', { count: selectedRowKeys.length })}
          </Button>
        )}
      />
      <Table
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        rowSelection={{
          selectedRowKeys,
          onChange: (keys) => setSelectedRowKeys(keys as number[]),
          getCheckboxProps: (record) => ({
            disabled: !canExportTable(record),
            title: !canExportTable(record) ? '无导出权限' : undefined,
          }),
        }}
        pagination={createStandardPagination({
          current: page,
          pageSize,
          total,
          onChange: (p, ps) => { setPage(p); setPageSize(ps); },
          showTotal: (t_count) => t('common.total', { count: t_count }),
        })}
        scroll={tableScroll()}
        locale={createTableLocale(emptyText)}
      />
      </Card>
    </>
  );
}
