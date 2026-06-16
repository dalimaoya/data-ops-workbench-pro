import { useEffect, useMemo, useState, useCallback } from 'react';
import {
  Card, Table, Button, Input, Select, Space, Tag, message, Typography, Tooltip, Alert, Popconfirm,
} from 'antd';
import { PlusOutlined, DeleteOutlined, SaveOutlined, CheckCircleOutlined, SendOutlined, ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from 'react-i18next';
import { useProjectContext } from '../../context/ProjectContext';
import PageHeader from '../../components/PageHeader';
import {
  listProjectForms, getProjectForm, createFormBatch, saveBatchRows, validateFormBatch, submitFormBatch,
  type ProjectFormItem, type BatchItem, type BatchValidateReport, type BatchRowPayload,
} from '../../api/formFill';

const { Text } = Typography;

interface SchemaField { field_name: string; field_alias?: string; required?: boolean; editable?: boolean; }
interface EditableRow { _key: string; [k: string]: unknown; }

let _seq = 0;
const newKey = () => `r${Date.now()}_${_seq++}`;

const BATCH_STATUS_COLOR: Record<string, string> = {
  draft: 'default', submitted: 'processing', approved: 'cyan', returned: 'warning',
  partially_returned: 'warning', written_back: 'success', partially_written_back: 'gold', failed: 'error',
};

export default function BatchFillPage() {
  const { t } = useTranslation();
  const { projectId, folderId, folders } = useProjectContext();

  const [forms, setForms] = useState<ProjectFormItem[]>([]);
  const [formId, setFormId] = useState<number | undefined>();
  const [form, setForm] = useState<ProjectFormItem | null>(null);
  const [targetFolder, setTargetFolder] = useState<number | undefined>(folderId);
  const [rows, setRows] = useState<EditableRow[]>([]);
  const [batch, setBatch] = useState<BatchItem | null>(null);
  const [report, setReport] = useState<BatchValidateReport | null>(null);
  const [loading, setLoading] = useState(false);

  const folderOptions = useMemo(() => folders.map(f => ({
    label: f.path === '/' ? f.folder_name : f.path, value: f.id,
  })), [folders]);

  const fields: SchemaField[] = useMemo(() => {
    const raw = (form?.form_schema as { fields?: SchemaField[] } | undefined)?.fields;
    return Array.isArray(raw) ? raw : [];
  }, [form]);

  // load multi-row forms in scope
  const loadForms = useCallback(async () => {
    // forms are project-scoped; do NOT filter by the current folder (the batch's target
    // folder is chosen separately below).
    try {
      const res = await listProjectForms({ project_id: projectId, status: 'enabled' });
      setForms((res.data.items || []).filter(f => Number(f.multi_row_enabled) === 1));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.loadFormsFailed'));
    }
  }, [projectId, t]);

  useEffect(() => { loadForms(); }, [loadForms]);
  useEffect(() => { setTargetFolder(folderId); }, [folderId]);

  const onSelectForm = useCallback(async (id: number) => {
    setFormId(id); setBatch(null); setReport(null); setRows([]);
    try {
      const res = await getProjectForm(id);
      setForm(res.data);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.loadFormFailed'));
    }
  }, [t]);

  const addRow = () => setRows(prev => [...prev, { _key: newKey() }]);
  const removeRow = (key: string) => setRows(prev => prev.filter(r => r._key !== key));
  const setCell = (key: string, name: string, value: string) =>
    setRows(prev => prev.map(r => (r._key === key ? { ...r, [name]: value } : r)));

  const invalidKeys = useMemo(() => {
    if (!report) return new Set<string>();
    return new Set(report.rows.filter(r => !r.valid).map(r => r.row_uid));
  }, [report]);

  const toPayload = (): BatchRowPayload[] => rows.map(r => {
    const data: Record<string, unknown> = {};
    fields.forEach(f => { if (r[f.field_name] !== undefined) data[f.field_name] = r[f.field_name]; });
    return { data, row_uid: r._key };
  });

  const doSave = async () => {
    if (!formId) return;
    if (!targetFolder) { message.warning(t('batchFill.selectFolderFirst')); return; }
    if (!rows.length) { message.warning(t('batchFill.addRowFirst')); return; }
    setLoading(true);
    try {
      const res = batch
        ? await saveBatchRows(batch.id, { rows: toPayload() })
        : await createFormBatch(formId, { folder_id: targetFolder, rows: toPayload() });
      setBatch(res.data); setReport(null);
      message.success(t('batchFill.saved'));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.saveFailed'));
    } finally { setLoading(false); }
  };

  const doValidate = async () => {
    if (!batch) { message.warning(t('batchFill.saveBeforeValidate')); return; }
    setLoading(true);
    try {
      const res = await validateFormBatch(batch.id);
      setReport(res.data);
      if (res.data.valid) message.success(t('batchFill.allValid'));
      else message.warning(t('batchFill.someInvalid', { count: res.data.invalid }));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.validateFailed'));
    } finally { setLoading(false); }
  };

  const doSubmit = async () => {
    if (!batch) { message.warning(t('batchFill.saveBeforeSubmit')); return; }
    setLoading(true);
    try {
      const res = await submitFormBatch(batch.id);
      setBatch(res.data);
      message.success(t('batchFill.submitted', { status: res.data.status }));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.submitFailed'));
    } finally { setLoading(false); }
  };

  const columns: ColumnsType<EditableRow> = [
    { title: '#', width: 48, render: (_v, _r, i) => i + 1 },
    ...fields.map(f => ({
      title: (
        <span>{f.field_alias || f.field_name}{f.required ? <Text type="danger"> *</Text> : null}</span>
      ),
      dataIndex: f.field_name,
      render: (_v: unknown, row: EditableRow) => (
        <Input
          size="small"
          value={(row[f.field_name] as string) ?? ''}
          status={invalidKeys.has(row._key) && f.required && !row[f.field_name] ? 'error' : undefined}
          onChange={e => setCell(row._key, f.field_name, e.target.value)}
          placeholder={f.field_alias || f.field_name}
        />
      ),
    })),
    {
      title: t('batchFill.colAction'), width: 64, fixed: 'right' as const,
      render: (_v, row) => (
        <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => removeRow(row._key)} />
      ),
    },
  ];

  const canEdit = !batch || ['draft', 'returned', 'partially_returned'].includes(batch.status);

  return (
    <div>
      <PageHeader title={t('batchFill.title')} description={t('batchFill.intro')} />
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <Text>{t('batchFill.form')}：</Text>
          <Select
            style={{ width: 280 }} placeholder={t('batchFill.selectForm')} value={formId}
            onChange={onSelectForm} showSearch optionFilterProp="label"
            options={forms.map(f => ({ label: `${f.form_name}（${f.table_alias || f.table_name}）`, value: f.id }))}
          />
          <Text>{t('batchFill.folder')}：</Text>
          <Select style={{ width: 200 }} placeholder={t('batchFill.selectFolder')} value={targetFolder}
                  onChange={setTargetFolder} options={folderOptions} disabled={!!batch} />
          <Button icon={<ReloadOutlined />} onClick={loadForms} size="small">{t('batchFill.refresh')}</Button>
        </Space>
        {forms.length === 0 && (
          <Alert style={{ marginTop: 8 }} type="info" showIcon message={t('batchFill.noMultiRowForms')} />
        )}
      </Card>

      {formId && (
        <Card
          size="small"
          title={
            <Space>
              {t('batchFill.gridTitle')}
              {batch && <Tag color={BATCH_STATUS_COLOR[batch.status] || 'default'}>{batch.batch_code} · {batch.status}</Tag>}
              {batch && batch.status === 'written_back' && <Tag color="success">{t('batchFill.writtenBack', { n: batch.row_written_back })}</Tag>}
              {batch && batch.status === 'partially_written_back' && <Tag color="gold">{t('batchFill.partialWriteback', { ok: batch.row_written_back, fail: batch.row_failed })}</Tag>}
            </Space>
          }
          extra={
            <Space>
              <Button icon={<PlusOutlined />} onClick={addRow} disabled={!canEdit} size="small">{t('batchFill.addRow')}</Button>
              <Button icon={<SaveOutlined />} onClick={doSave} loading={loading} disabled={!canEdit} size="small">{t('batchFill.saveDraft')}</Button>
              <Button icon={<CheckCircleOutlined />} onClick={doValidate} loading={loading} disabled={!batch} size="small">{t('batchFill.validate')}</Button>
              <Popconfirm title={t('batchFill.submitConfirm')} onConfirm={doSubmit} okText={t('batchFill.ok')} cancelText={t('batchFill.cancel')}>
                <Button type="primary" icon={<SendOutlined />} loading={loading} disabled={!batch || !canEdit} size="small">{t('batchFill.submit')}</Button>
              </Popconfirm>
            </Space>
          }
        >
          {report && !report.valid && (
            <Alert style={{ marginBottom: 8 }} type="warning" showIcon
                   message={t('batchFill.someInvalid', { count: report.invalid })} />
          )}
          <Table<EditableRow>
            rowKey="_key" size="small" columns={columns} dataSource={rows} pagination={false}
            scroll={{ x: 'max-content', y: 420 }}
            locale={{ emptyText: <Tooltip title={t('batchFill.addRow')}><span>{t('batchFill.emptyGrid')}</span></Tooltip> }}
          />
        </Card>
      )}
    </div>
  );
}
