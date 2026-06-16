import { useState, useEffect, useCallback } from 'react';
import {
  Alert, Card, Table, Space, Button, Input, Select, DatePicker, Modal, Tag,
  Descriptions, message,
} from 'antd';
import { ExclamationCircleOutlined, RollbackOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  listBackupVersions,
  getBackupVersionDetail,
  previewRollbackVersion,
  rollbackVersion,
  type BackupVersion,
  type BackupVersionDetail,
  type RollbackPreview,
} from '../../api/backupVersion';
import { listDatasources } from '../../api/datasource';
import { formatBeijingTime } from '../../utils/formatTime';
import { useTranslation } from 'react-i18next';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import DetailDrawer, { DETAIL_DRAWER_WIDTH } from '../../components/DetailDrawer';
import DangerConfirmContent from '../../components/DangerConfirmContent';
import ExecutionResultContent from '../../components/ExecutionResultContent';
import { useProjectContext } from '../../context/ProjectContext';
import {
  TIME_COLUMN_WIDTH,
  WIDE_ACTION_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
} from '../../utils/tableUi';

const { RangePicker } = DatePicker;
export default function VersionRollback() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { projectId } = useProjectContext();
  const [searchParams, setSearchParams] = useSearchParams();
  const backupVersionParam = searchParams.get('backup_version_no') || '';
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<BackupVersion[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  // Filters
  const [datasourceId, setDatasourceId] = useState<number | undefined>();
  const [tableName, setTableName] = useState('');
  const [backupVersionNo, setBackupVersionNo] = useState(backupVersionParam);
  const [operatorUser, setOperatorUser] = useState('');
  const [timeRange, setTimeRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);

  // Datasource options
  const [dsOptions, setDsOptions] = useState<{ value: number; label: string }[]>([]);

  // Detail modal
  const [detailVisible, setDetailVisible] = useState(false);
  const [detail, setDetail] = useState<BackupVersionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // Rollback modal
  const [rollbackTarget, setRollbackTarget] = useState<BackupVersion | null>(null);
  const [rollbackLoading, setRollbackLoading] = useState(false);
  const [rollbackPreview, setRollbackPreview] = useState<RollbackPreview | null>(null);
  const [rollbackPreviewLoading, setRollbackPreviewLoading] = useState(false);

  useEffect(() => {
    if (!projectId) return;
    setDatasourceId(undefined);
    setPage(1);
    listDatasources({ project_id: projectId }).then(res => {
      const list = Array.isArray(res.data) ? res.data : [];
      setDsOptions(list.map((d: any) => ({ value: d.id, label: d.datasource_name })));
    });
  }, [projectId]);

  useEffect(() => {
    setBackupVersionNo(backupVersionParam);
    setPage(1);
  }, [backupVersionParam]);

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const params: Record<string, unknown> = { project_id: projectId, page, page_size: pageSize };
      if (datasourceId) params.datasource_id = datasourceId;
      if (tableName) params.table_name = tableName;
      if (backupVersionNo.trim()) params.backup_version_no = backupVersionNo.trim();
      if (operatorUser) params.operator_user = operatorUser;
      if (timeRange) {
        params.start_time = timeRange[0].format('YYYY-MM-DDTHH:mm:ss');
        params.end_time = timeRange[1].format('YYYY-MM-DDTHH:mm:ss');
      }
      const res = await listBackupVersions(params);
      setData(res.data.items);
      setTotal(res.data.total);
    } catch {
      message.error(t('versionRollback.loadFailed'));
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, projectId, datasourceId, tableName, backupVersionNo, operatorUser, timeRange]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const syncBackupVersionParam = (value: string) => {
    const nextParams = new URLSearchParams(searchParams);
    if (value.trim()) {
      nextParams.set('backup_version_no', value.trim());
    } else {
      nextParams.delete('backup_version_no');
    }
    setSearchParams(nextParams, { replace: true });
  };

  const handleViewDetail = async (record: BackupVersion) => {
    setDetailLoading(true);
    setDetailVisible(true);
    try {
      const res = await getBackupVersionDetail(record.id);
      setDetail(res.data);
    } catch {
      message.error(t('versionRollback.detailLoadFailed'));
    } finally {
      setDetailLoading(false);
    }
  };

  const handleRollback = async (record: BackupVersion) => {
    setRollbackTarget(record);
    setRollbackPreview(null);
    setRollbackPreviewLoading(true);
    try {
      const res = await previewRollbackVersion(record.id);
      setRollbackPreview(res.data);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('versionRollback.previewFailed'));
    } finally {
      setRollbackPreviewLoading(false);
    }
  };

  const confirmRollback = async () => {
    if (!rollbackTarget) return;
    setRollbackLoading(true);
    try {
      const res = await rollbackVersion(rollbackTarget.id);
      Modal.success({
        title: res.data.message || t('versionRollback.rollbackSuccess'),
        width: 560,
        okText: t('common.close'),
        content: (
          <ExecutionResultContent
            message={t('versionRollback.rollbackResultMessage')}
            items={[
              { label: t('versionRollback.targetTable'), value: rollbackTarget.table_alias || rollbackTarget.table_name },
              { label: t('versionRollback.rollbackBatch'), value: res.data.rollback_batch_no },
              { label: t('versionRollback.versionNo'), value: res.data.backup_version_no },
              { label: t('versionRollback.triggerRollback'), value: res.data.pre_rollback_backup_no },
              { label: t('versionRollback.restoredRows'), value: t('versionRollback.records', { count: res.data.restored_record_count }) },
            ]}
            onViewLog={() => {
              Modal.destroyAll();
              navigate(`/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(res.data.rollback_batch_no)}`);
            }}
          />
        ),
      });
      setRollbackTarget(null);
      fetchData();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('versionRollback.rollbackFailed'));
    } finally {
      setRollbackLoading(false);
    }
  };

	  const columns: ColumnsType<BackupVersion> = [
    { title: t('versionRollback.versionNo'), dataIndex: 'backup_version_no', width: 200 },
    { title: t('common.datasource'), dataIndex: 'datasource_name', width: 150 },
    { title: t('common.tableName'), dataIndex: 'table_name', width: 150,
      render: (v, r) => r.table_alias ? `${r.table_alias}（${v}）` : v },
    { title: t('versionRollback.backupTime'), dataIndex: 'backup_time', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    { title: t('versionRollback.triggerType'), dataIndex: 'trigger_type', width: 140,
      render: v => {
        const map: Record<string, string> = {
          'triggered_by_writeback': t('versionRollback.triggerWriteback'),
          'triggered_by_rollback': t('versionRollback.triggerRollback'),
          'triggered_by_import': t('versionRollback.triggerImport'),
          'triggered_by_inline_update': t('versionRollback.triggerInlineUpdate'),
          'triggered_by_batch_insert': t('versionRollback.triggerBatchInsert'),
          'triggered_by_delete': t('versionRollback.triggerDelete'),
          'triggered_by_clear': t('versionRollback.triggerClear'),
          'triggered_by_scene_restore': t('versionRollback.triggerSceneRestore'),
        };
        return map[v] || v;
      },
    },
    { title: t('versionRollback.relatedBatch'), dataIndex: 'related_writeback_batch_no', width: 200 },
    { title: t('common.operator'), dataIndex: 'operator_user', width: 100 },
    { title: t('versionRollback.recordCount'), dataIndex: 'record_count', width: 100 },
    {
      title: t('versionRollback.canRollback'), dataIndex: 'can_rollback', width: 80,
      render: v => v ? <Tag color="green">{t('common.yes')}</Tag> : <Tag color="default">{t('common.no')}</Tag>,
    },
    {
      title: t('common.operation'), fixed: 'right', width: WIDE_ACTION_COLUMN_WIDTH,
      render: (_, record) => (
        <Space>
          <Button type="link" size="small" onClick={() => handleViewDetail(record)}>
            {t('common.detail')}
          </Button>
	          <Button
	            type="link" size="small"
	            disabled={!record.can_rollback || record.storage_status !== 'valid' || !record.effective_actions?.includes('rollback')}
	            title={!record.effective_actions?.includes('rollback') ? t('versionRollback.noRollbackPermission') : undefined}
	            onClick={() => handleRollback(record)}
	            icon={<RollbackOutlined />}
	          >
            {t('versionRollback.rollback')}
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      <PageHeader title={t('versionRollback.title')} description={t('pageIntro.versionRollback')} />
      <Card style={{ marginBottom: 16 }}>
        <PageToolbar style={{ marginBottom: 0 }}>
            <Select
              placeholder={t('common.datasource')} allowClear style={{ width: 180 }}
              options={dsOptions}
              value={datasourceId}
              onChange={v => { setDatasourceId(v); setPage(1); }}
            />
            <Input placeholder={t('common.tableName')} allowClear style={{ width: 160 }}
              value={tableName}
              onChange={e => { setTableName(e.target.value); setPage(1); }}
            />
            <Input placeholder={t('versionRollback.versionNo')} allowClear style={{ width: 190 }}
              value={backupVersionNo}
              onChange={e => { setBackupVersionNo(e.target.value); setPage(1); }}
            />
            <Input placeholder={t('common.operator')} allowClear style={{ width: 120 }}
              value={operatorUser}
              onChange={e => { setOperatorUser(e.target.value); setPage(1); }}
            />
            <RangePicker showTime
              value={timeRange}
              onChange={v => { setTimeRange(v as any); setPage(1); }}
            />
            <Button type="primary" onClick={() => { syncBackupVersionParam(backupVersionNo); setPage(1); fetchData(); }}>{t('common.search')}</Button>
            <Button onClick={() => {
              setDatasourceId(undefined); setTableName(''); setBackupVersionNo(''); setOperatorUser(''); setTimeRange(null); syncBackupVersionParam(''); setPage(1);
            }}>{t('common.reset')}</Button>
        </PageToolbar>
      </Card>

      <Card>
        <Table
          rowKey="id"
          columns={columns}
          dataSource={data}
          loading={loading}
          scroll={tableScroll(1400)}
          pagination={createStandardPagination({
            current: page, pageSize, total,
            showTotal: (total) => t('common.total', { count: total }),
            onChange: (p, ps) => { setPage(p); setPageSize(ps); },
          })}
          locale={createTableLocale(t('common.noData'))}
        />
      </Card>

      {/* Detail Drawer */}
      <DetailDrawer
        title={t('versionRollback.detailTitle')}
        subtitle={detail?.backup_version_no}
        open={detailVisible}
        width={DETAIL_DRAWER_WIDTH}
        onClose={() => setDetailVisible(false)}
        loading={detailLoading}
      >
        {detail && (
          <Descriptions column={2} bordered size="small">
            <Descriptions.Item label={t('versionRollback.versionNo')}>{detail.backup_version_no}</Descriptions.Item>
            <Descriptions.Item label={t('common.datasource')}>{detail.datasource_name}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.originalTable')}>{detail.table_name}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.backupTableName')}>{detail.backup_table_name}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.recordCount')}>{detail.record_count}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.storageStatus')}>
              <Tag color={detail.storage_status === 'valid' ? 'green' : 'red'}>
                {detail.storage_status}
              </Tag>
            </Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.triggerType')}>{detail.trigger_type}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.relatedBatch')}>{detail.related_writeback_batch_no || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.backupStarted')}>{formatBeijingTime(detail.backup_started_at)}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.backupFinished')}>{formatBeijingTime(detail.backup_finished_at)}</Descriptions.Item>
            <Descriptions.Item label={t('common.operator')}>{detail.operator_user}</Descriptions.Item>
            <Descriptions.Item label={t('versionRollback.createdAt')}>{formatBeijingTime(detail.created_at)}</Descriptions.Item>
            {detail.remark && (
              <Descriptions.Item label={t('common.remark')} span={2}>{detail.remark}</Descriptions.Item>
            )}
            {detail.writeback_info && (
              <>
                <Descriptions.Item label={t('versionRollback.writebackBatch')} span={2}>
                  {detail.writeback_info.writeback_batch_no}
                  {' — '}
                  {t('versionRollback.writebackSuccess')} {detail.writeback_info.success_row_count} / {t('versionRollback.writebackFailed')} {detail.writeback_info.failed_row_count}
                  {' — '}
                  <Tag color={detail.writeback_info.writeback_status === 'success' ? 'green' : 'red'}>
                    {detail.writeback_info.writeback_status}
                  </Tag>
                </Descriptions.Item>
              </>
            )}
          </Descriptions>
        )}
      </DetailDrawer>

      {/* Rollback Confirmation Modal */}
      <Modal
        title={
          <Space>
            <ExclamationCircleOutlined style={{ color: '#faad14' }} />
            <span>{t('versionRollback.confirmRollback')}</span>
          </Space>
        }
        open={!!rollbackTarget}
        onCancel={() => setRollbackTarget(null)}
        onOk={confirmRollback}
        confirmLoading={rollbackLoading}
        okText={t('versionRollback.confirmRollback')}
        okButtonProps={{ danger: true, disabled: rollbackPreviewLoading || rollbackPreview?.can_rollback === false }}
      >
        {rollbackTarget && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {rollbackPreviewLoading && <Alert type="info" showIcon message={t('versionRollback.previewing')} />}
            {rollbackPreview?.blocking_warnings?.map((warning) => (
              <Alert key={warning} type="error" showIcon message={warning} />
            ))}
            {rollbackPreview?.warnings?.map((warning) => (
              <Alert key={warning} type="warning" showIcon message={warning} />
            ))}
            <DangerConfirmContent
              message={t('versionRollback.riskWarning')}
              description={t('versionRollback.confirmRollback')}
              items={[
                { label: t('versionRollback.targetTable'), value: rollbackTarget.table_alias || rollbackTarget.table_name },
                { label: t('versionRollback.versionNo'), value: rollbackTarget.backup_version_no },
                { label: t('versionRollback.backupTime'), value: formatBeijingTime(rollbackTarget.backup_time) },
                {
                  label: t('versionRollback.currentRecordCount'),
                  value: rollbackPreview ? t('versionRollback.records', { count: rollbackPreview.current_record_count }) : '-',
                },
                {
                  label: t('versionRollback.backupRecordCount'),
                  value: rollbackPreview ? t('versionRollback.records', { count: rollbackPreview.backup_record_count }) : t('versionRollback.records', { count: rollbackTarget.record_count }),
                },
              ]}
              warnings={[
                t('versionRollback.riskTip1'),
                t('versionRollback.riskTip2'),
                t('versionRollback.riskTip3'),
              ]}
            />
          </Space>
        )}
      </Modal>
    </>
  );
}
