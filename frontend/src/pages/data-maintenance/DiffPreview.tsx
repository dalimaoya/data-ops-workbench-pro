import { useState, useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { Alert, Card, Table, Tag, Space, Button, Descriptions, message, Modal, Result } from 'antd';
import { ArrowLeftOutlined, CheckCircleOutlined, FileExcelOutlined } from '@ant-design/icons';
import { getImportDiff, executeWriteback, downloadCompareReport } from '../../api/dataMaintenance';
import type { DiffResponse, WritebackResult } from '../../api/dataMaintenance';
import { useAuth } from '../../context/AuthContext';
import { useTranslation } from 'react-i18next';
import { createStandardPagination, createTableLocale, renderTableTime, tableScroll } from '../../utils/tableUi';
import ImpactAssessPanel from './ImpactAssessPanel';
import DangerConfirmContent from '../../components/DangerConfirmContent';

export default function DiffPreview() {
  const { t } = useTranslation();
  const { taskId } = useParams<{ taskId: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();
  const canWriteback = user?.role === 'superadmin' || user?.role === 'admin' || user?.role === 'operator';
  const tid = Number(taskId);

  const [loading, setLoading] = useState(false);
  const [diffData, setDiffData] = useState<DiffResponse | null>(null);
  const [writingBack, setWritingBack] = useState(false);
  const [writeResult, setWriteResult] = useState<WritebackResult | null>(null);

  useEffect(() => {
    setLoading(true);
    getImportDiff(tid)
      .then(res => setDiffData(res.data))
      .catch(() => message.error(t('diffPreview.diffFetchFailed')))
      .finally(() => setLoading(false));
  }, [tid]);

  const handleWriteback = () => {
    if (!diffData) return;
    if (diffData.failed_rows > 0) {
      message.warning(t('diffPreview.hasFailedRows'));
      return;
    }
    if (!diffData.diff_rows || diffData.diff_rows.length === 0) {
      message.info(t('diffPreview.noActionableChanges'));
      return;
    }
    Modal.confirm({
      title: t('diffPreview.confirmWritebackTitle'),
      width: 560,
      content: (
        <DangerConfirmContent
          message={t('diffPreview.confirmWritebackContent')}
          items={[
            { label: t('common.tableName'), value: diffData.table_alias || diffData.table_name || '-' },
            { label: t('diffPreview.batchNo'), value: diffData.import_batch_no },
            { label: t('diffPreview.writebackDiffs'), value: t('diffPreview.itemsCount', { count: diffData.diff_rows.length }) },
            { label: t('diffPreview.passedRows'), value: t('diffPreview.rowsCount', { count: diffData.passed_rows }) },
          ]}
          warnings={[
            t('diffPreview.warnRealWrite'),
            t('diffPreview.warnBackupAudit'),
          ]}
        />
      ),
      okText: t('diffPreview.confirmWriteback'),
      okType: 'danger',
      cancelText: t('common.cancel'),
      onOk: async () => {
        setWritingBack(true);
        try {
          const res = await executeWriteback(tid);
          setWriteResult(res.data);
          message.success(t('diffPreview.writebackComplete'));
        } catch (e: unknown) {
          const err = e as { response?: { data?: { detail?: string } } };
          message.error(err?.response?.data?.detail || t('diffPreview.writebackFailed'));
        } finally {
          setWritingBack(false);
        }
      },
    });
  };

  // Write result view
  if (writeResult) {
    const resultStatus = writeResult.status === 'success' ? 'success' : writeResult.status === 'failed' ? 'error' : 'warning';
    const resultTitle = writeResult.status === 'success'
      ? t('diffPreview.writebackSuccess')
      : writeResult.status === 'failed'
        ? t('diffPreview.writebackFailedResult')
        : t('diffPreview.writebackPartial');

    return (
      <Card>
        <Result
          status={resultStatus}
          title={resultTitle}
          subTitle={t('diffPreview.writebackSummary', { updated: writeResult.updated, inserted: writeResult.inserted, deleted: writeResult.deleted ?? 0, failed: writeResult.failed })}
          extra={[
            <Button key="back" onClick={() => navigate(`/data-maintenance/browse/${diffData?.table_config_id}`)}>
              {t('diffPreview.backToBrowse')}
            </Button>,
            <Button key="home" type="primary" onClick={() => navigate('/data-maintenance')}>
              {t('diffPreview.backToMaintenance')}
            </Button>,
            <Button
              key="log"
              type="primary"
              onClick={() => navigate(`/log-center?tab=writeback&writeback_batch_no=${encodeURIComponent(writeResult.writeback_batch_no)}`)}
            >
              {t('diffPreview.viewWritebackLog')}
            </Button>,
          ]}
        >
          <Descriptions column={2} bordered size="small" style={{ marginTop: 16 }}>
            <Descriptions.Item label={t('diffPreview.writebackBatchNo')}>{writeResult.writeback_batch_no}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.backupVersionNo')}>{writeResult.backup_version_no}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.backupTableName')}>{writeResult.backup_table}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.backupRecordCount')}>{writeResult.backup_record_count}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.updatedRows')}>{writeResult.updated}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.insertedRows')}>{writeResult.inserted}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.deletedRows', '删除行数')}>{writeResult.deleted ?? 0}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.operatorUser')}>{writeResult.operator_user}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.finishedTime')}>{renderTableTime(writeResult.finished_at)}</Descriptions.Item>
          </Descriptions>

          {writeResult.failed_details && writeResult.failed_details.length > 0 && (
            <Card title={t('diffPreview.failedDetails')} size="small" style={{ marginTop: 16 }}>
              {writeResult.failed_details.map((d, i) => (
                <div key={i} style={{ color: '#ff4d4f', fontSize: 13 }}>
                  {t('diffPreview.rowNum')}{d.row_num} (PK: {d.pk_key}): {d.error}
                </div>
              ))}
            </Card>
          )}
        </Result>
      </Card>
    );
  }

  const diffColumns = [
    { title: t('diffPreview.rowNum'), dataIndex: 'row_num', key: 'row_num', width: 70 },
    { title: t('diffPreview.pkValue'), dataIndex: 'pk_key', key: 'pk_key', width: 150 },
    { title: t('diffPreview.fieldName'), dataIndex: 'field_alias', key: 'field_alias', width: 150 },
    {
      title: t('diffPreview.oldValue'),
      dataIndex: 'old_value',
      key: 'old_value',
      render: (v: string | null, record: { change_type?: string }) =>
        record.change_type === 'insert'
          ? <span style={{ color: '#999', fontStyle: 'italic' }}>—</span>
          : <span style={{ color: '#999' }}>{v ?? 'NULL'}</span>,
    },
    {
      title: t('diffPreview.newValue'),
      dataIndex: 'new_value',
      key: 'new_value',
      render: (v: string | null, record: { change_type?: string }) =>
        record.change_type === 'delete'
          ? <span style={{ color: '#ff4d4f', fontStyle: 'italic', textDecoration: 'line-through' }}>—</span>
          : <span style={{ color: record.change_type === 'insert' ? '#52c41a' : '#1890ff', fontWeight: 500 }}>{v ?? 'NULL'}</span>,
    },
    {
      title: t('diffPreview.changeType'),
      dataIndex: 'change_type',
      key: 'change_type',
      width: 80,
      render: (v: string) => {
        const map: Record<string, { color: string; label: string }> = {
          update: { color: 'orange', label: t('diffPreview.changeUpdate') },
          insert: { color: 'green', label: t('diffPreview.changeInsert') },
          delete: { color: 'red', label: t('diffPreview.changeDelete', '删除') },
        };
        const info = map[v] || { color: 'default', label: v };
        return <Tag color={info.color}>{info.label}</Tag>;
      },
    },
  ];

  // Count update vs insert diff rows
  const updateDiffCount = diffData?.diff_rows?.filter(d => d.change_type === 'update').length ?? 0;
  const insertDiffCount = diffData?.diff_rows?.filter(d => d.change_type === 'insert').length ?? 0;
  const deleteDiffCount = diffData?.diff_rows?.filter(d => d.change_type === 'delete').length ?? 0;
  const actionableDiffCount = diffData?.diff_rows?.length ?? 0;
  const validationErrors = diffData?.errors || [];
  type ValidationErrorItem = NonNullable<DiffResponse['errors']>[number];
  const validationErrorColumns = [
    { title: t('importPage.errorRow'), dataIndex: 'row', key: 'row', width: 80 },
    { title: t('importPage.errorField'), dataIndex: 'field', key: 'field', width: 140 },
    { title: t('importPage.errorType'), dataIndex: 'type', key: 'type', width: 120, render: (value: string) => <Tag color="error">{value}</Tag> },
    { title: t('importPage.errorValue'), dataIndex: 'value', key: 'value', width: 180, ellipsis: true, render: (value: string | undefined) => value || '-' },
    { title: t('importPage.errorMessage'), dataIndex: 'message', key: 'message', ellipsis: true },
  ];

  return (
    <div>
      <Card
        title={
          <Space>
            <Button icon={<ArrowLeftOutlined />} type="text" onClick={() => navigate(`/data-maintenance/import/${diffData?.table_config_id}`, { replace: true })} />
            <span>{t('diffPreview.title')}</span>
          </Space>
        }
        style={{ marginBottom: 16 }}
      >
        {diffData && (
          <Descriptions column={4} size="small">
            <Descriptions.Item label={t('common.tableName')}>{diffData.table_alias || diffData.table_name}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.batchNo')}>{diffData.import_batch_no}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.configVersion')}>v{diffData.config_version}</Descriptions.Item>
            <Descriptions.Item label={t('diffPreview.importer')}>{diffData.operator_user}</Descriptions.Item>
          </Descriptions>
        )}
      </Card>

      {/* Summary cards */}
      {diffData && (
        <div style={{ display: 'flex', gap: 16, marginBottom: 16 }}>
          <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
            <div style={{ fontSize: 24, fontWeight: 'bold' }}>{diffData.passed_rows}</div>
            <div style={{ color: '#666' }}>{t('diffPreview.operationRecords')}</div>
          </Card>
          <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
            <div style={{ fontSize: 24, fontWeight: 'bold', color: '#1890ff' }}>{updateDiffCount}</div>
            <div style={{ color: '#666' }}>{t('diffPreview.updateDiffs')}</div>
          </Card>
          {(diffData.new_count ?? 0) > 0 && (
            <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
              <div style={{ fontSize: 24, fontWeight: 'bold', color: '#52c41a' }}>{diffData.new_count}</div>
              <div style={{ color: '#666' }}>{t('diffPreview.newRows')}</div>
            </Card>
          )}
          {insertDiffCount > 0 && (
            <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
              <div style={{ fontSize: 24, fontWeight: 'bold', color: '#52c41a' }}>{insertDiffCount}</div>
              <div style={{ color: '#666' }}>{t('diffPreview.insertDiffs')}</div>
            </Card>
          )}
          {deleteDiffCount > 0 && (
            <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
              <div style={{ fontSize: 24, fontWeight: 'bold', color: '#ff4d4f' }}>{deleteDiffCount}</div>
              <div style={{ color: '#666' }}>{t('diffPreview.deleteRows', '删除行')}</div>
            </Card>
          )}
          <Card size="small" style={{ flex: 1, textAlign: 'center' }}>
            <div style={{ fontSize: 24, fontWeight: 'bold', color: '#ff4d4f' }}>{diffData.failed_rows}</div>
            <div style={{ color: '#666' }}>{t('diffPreview.failedRecords')}</div>
          </Card>
        </div>
      )}

      <Card>
        {diffData && validationErrors.length > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
            message={t('diffPreview.validationErrorSummary', { count: validationErrors.length })}
          />
        )}
        {diffData && validationErrors.length > 0 && (
          <Table<ValidationErrorItem>
            rowKey={(_record, index) => `error-${index}`}
            columns={validationErrorColumns}
            dataSource={validationErrors}
            pagination={createStandardPagination({
              pageSize: 10,
              showTotal: total => t('common.total', { count: total }),
            })}
            size="small"
            style={{ marginBottom: 16 }}
            scroll={tableScroll(820)}
            locale={createTableLocale(t('common.noData'))}
          />
        )}
        {diffData && actionableDiffCount === 0 && !loading && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message={t('diffPreview.noActionableChanges')}
          />
        )}
        <Table
          rowKey={(_r, i) => String(i)}
          columns={diffColumns}
          dataSource={diffData?.diff_rows || []}
          loading={loading}
          scroll={tableScroll(800)}
          pagination={createStandardPagination({
            pageSize: 50,
            showTotal: total => t('diffPreview.totalDiff', { count: total }),
          })}
          locale={createTableLocale(t('common.noData'))}
          size="small"
          rowClassName={(record) => record.change_type === 'insert' ? 'ant-table-row-insert' : record.change_type === 'delete' ? 'ant-table-row-delete' : ''}
        />

        <div style={{ marginTop: 16, textAlign: 'right' }}>
          <Space>
            {diffData && diffData.diff_rows && diffData.diff_rows.length > 0 && (
              <Button
                icon={<FileExcelOutlined />}
                onClick={async () => {
                  try {
                    const res = await downloadCompareReport(diffData.table_config_id, tid, 'excel');
                    const url = window.URL.createObjectURL(new Blob([res.data]));
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = `compare_report_${tid}.xlsx`;
                    a.click();
                    window.URL.revokeObjectURL(url);
                    message.success(t('diffPreview.reportDownloaded'));
                  } catch {
                    message.error(t('diffPreview.reportFailed'));
                  }
                }}
              >
                {t('diffPreview.exportCompareReport')}
              </Button>
            )}
            <Button onClick={() => navigate(`/data-maintenance/import/${diffData?.table_config_id}`, { replace: true })}>{t('diffPreview.backToValidation')}</Button>
            <Button onClick={() => navigate(`/data-maintenance/browse/${diffData?.table_config_id}`)}>{t('diffPreview.cancelOperation')}</Button>
            {canWriteback && (
              <Button
                type="primary"
                icon={<CheckCircleOutlined />}
                loading={writingBack}
                disabled={!diffData || diffData.failed_rows > 0 || actionableDiffCount === 0}
                onClick={handleWriteback}
              >
                {t('diffPreview.confirmWriteback')}
              </Button>
            )}
            {diffData && diffData.failed_rows > 0 && (
              <span style={{ color: '#ff4d4f', fontSize: 12 }}>{t('diffPreview.hasFailedRows')}</span>
            )}
          </Space>
        </div>
      </Card>

      {/* 回写影响评估 - 独立区域 */}
      {canWriteback && diffData && diffData.diff_rows && diffData.diff_rows.length > 0 && (
        <ImpactAssessPanel
          tableId={diffData.table_config_id}
          changes={diffData.diff_rows.map((r: any) => ({
            row_pk: r.pk_key,
            field_name: r.field_alias || r.field_name,
            old_value: r.old_value,
            new_value: r.new_value,
            change_type: r.change_type,
          }))}
        />
      )}

      {/* Style for insert and delete rows */}
      <style>{`
        .ant-table-row-insert td {
          background-color: #f6ffed !important;
        }
        .ant-table-row-delete td {
          background-color: #fff1f0 !important;
        }
      `}</style>
    </div>
  );
}
