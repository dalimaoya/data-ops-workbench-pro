import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Modal, Select, Input, Table, Tag, Space, Button, Alert, message } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { getRemoteTables, listTableConfigs, type RemoteTableInfo } from '../../api/tableConfig';
import { getDatasourceDatabases, type Datasource } from '../../api/datasource';
import { buildDatasourceOptions } from '../../utils/datasourceOptions';
import { getPreferredDatabase } from '../../utils/databaseOptions';

// Unified onboarding entry: pick 1..N physical tables, then count-adaptive — one
// table goes to the focused single-table config; many go to the batch wizard.
interface Props {
  open: boolean;
  onClose: () => void;
  datasources: Datasource[];
  projectId?: number;
  folderId?: number;
  onlineStatus: Record<string, boolean>;
  defaultDatasourceId?: number;
  defaultDbName?: string;
}

export default function TableOnboardPicker({
  open, onClose, datasources, projectId, folderId, onlineStatus, defaultDatasourceId, defaultDbName,
}: Props) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [dsId, setDsId] = useState<number | undefined>(defaultDatasourceId);
  const [databases, setDatabases] = useState<string[]>([]);
  const [dbName, setDbName] = useState<string | undefined>(defaultDbName);
  const [tables, setTables] = useState<RemoteTableInfo[]>([]);
  const [managed, setManaged] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string[]>([]);
  const [keyword, setKeyword] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => { if (open) { setDsId(defaultDatasourceId); setDbName(defaultDbName); setSelected([]); } }, [open, defaultDatasourceId, defaultDbName]);

  // databases for the chosen datasource
  useEffect(() => {
    if (!open || !dsId) { setDatabases([]); return; }
    getDatasourceDatabases(dsId).then(res => {
      const dbs = res.data.databases || [];
      setDatabases(dbs);
      setDbName(prev => (prev && dbs.includes(prev) ? prev : getPreferredDatabase(dbs, datasources.find(d => d.id === dsId)?.database_name)));
    }).catch(() => setDatabases([]));
  }, [open, dsId, datasources]);

  // remote tables + which are already onboarded
  useEffect(() => {
    if (!open || !dsId) { setTables([]); setManaged(new Set()); return; }
    setLoading(true);
    setSelected([]);
    Promise.all([
      getRemoteTables(dsId, dbName ? { db_name: dbName } : {}),
      listTableConfigs({ project_id: projectId, datasource_id: dsId, db_name: dbName, page: 1, page_size: 500 }),
    ]).then(([remoteRes, cfgRes]) => {
      setTables(remoteRes.data.tables || []);
      setManaged(new Set((cfgRes.data || []).map(c => c.table_name)));
    }).catch(() => { setTables([]); setManaged(new Set()); })
      .finally(() => setLoading(false));
  }, [open, dsId, dbName, projectId]);

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return tables.filter(t0 => !kw || t0.table_name.toLowerCase().includes(kw) || (t0.table_comment || '').toLowerCase().includes(kw));
  }, [tables, keyword]);

  const selectableNames = useMemo(() => rows.filter(r => !managed.has(r.table_name)).map(r => r.table_name), [rows, managed]);

  const proceed = () => {
    if (!dsId || selected.length === 0) { message.warning(t('tableConfig.pickAtLeastOne')); return; }
    const q = new URLSearchParams();
    q.set('project_id', String(projectId || ''));
    q.set('folder_id', String(folderId || ''));
    q.set('datasource_id', String(dsId));
    if (dbName) q.set('db_name', dbName);
    onClose();
    if (selected.length === 1) {
      q.set('table_name', selected[0]);
      navigate(`/table-config/create?${q.toString()}`);
    } else {
      const bq = new URLSearchParams({ ds: String(dsId), onboard: selected.join(',') });
      if (dbName) bq.set('db', dbName);
      navigate(`/db-maintenance?${bq.toString()}`);
    }
  };

  return (
    <Modal
      title={t('tableConfig.onboardTitle')}
      open={open}
      onCancel={onClose}
      width={760}
      footer={
        <Space>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="primary" disabled={selected.length === 0} onClick={proceed}>
            {selected.length <= 1 ? t('tableConfig.nextSingle') : t('tableConfig.nextBatch', { n: selected.length })}
          </Button>
        </Space>
      }
    >
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message={t('tableConfig.onboardHint')} />
      <Space wrap style={{ marginBottom: 12 }}>
        <Select
          placeholder={t('common.datasource')} style={{ width: 220 }} value={dsId}
          options={buildDatasourceOptions(datasources, onlineStatus)}
          onChange={v => { setDsId(v); setDbName(undefined); }}
        />
        {databases.length > 0 && (
          <Select
            showSearch placeholder={t('tableConfig.selectDatabase')} style={{ width: 180 }} value={dbName}
            options={databases.map(d => ({ label: d, value: d }))} onChange={setDbName}
          />
        )}
        <Input
          placeholder={t('tableConfig.searchTableOrAlias')} prefix={<SearchOutlined />} style={{ width: 200 }}
          allowClear value={keyword} onChange={e => setKeyword(e.target.value)}
        />
      </Space>
      <Table<RemoteTableInfo>
        rowKey="table_name" size="small" loading={loading} dataSource={rows} pagination={{ pageSize: 8, size: 'small' }}
        scroll={{ y: 280 }}
        rowSelection={{
          selectedRowKeys: selected,
          onChange: keys => setSelected(keys as string[]),
          getCheckboxProps: (r) => ({ disabled: managed.has(r.table_name) }),
          selections: [
            { key: 'all-unmanaged', text: t('tableConfig.selectAllUnmanaged'), onSelect: () => setSelected(selectableNames) },
            { key: 'none', text: t('tableConfig.clearSelection'), onSelect: () => setSelected([]) },
          ],
        }}
        columns={[
          { title: t('common.tableName'), dataIndex: 'table_name' },
          { title: t('tableConfig.tableComment'), dataIndex: 'table_comment', render: (v?: string) => v || '-' },
          {
            title: t('tableConfig.onboardStatus'), width: 90,
            render: (_: unknown, r: RemoteTableInfo) => (managed.has(r.table_name)
              ? <Tag color="green">{t('tableConfig.alreadyOnboarded')}</Tag>
              : <Tag>{t('tableConfig.notOnboarded')}</Tag>),
          },
        ]}
      />
    </Modal>
  );
}
