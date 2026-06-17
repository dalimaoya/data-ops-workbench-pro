import { Suspense, lazy, useEffect, useMemo, useState, useCallback, useRef } from 'react';
import {
  Card, Button, Select, Space, Tag, message, Typography, Alert, Popconfirm, Spin,
} from 'antd';
import { SaveOutlined, CheckCircleOutlined, SendOutlined, ReloadOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { useProjectContext } from '../../context/ProjectContext';
import PageHeader from '../../components/PageHeader';
import {
  listProjectForms, getProjectForm, createFormBatch, saveBatchRows, validateFormBatch, submitFormBatch,
  type ProjectFormItem, type BatchItem, type BatchValidateReport, type BatchRowPayload,
} from '../../api/formFill';
import type { LedgerColumn, LedgerRow, UniverLedgerGridHandle } from './UniverLedgerGrid';

// Univer pulls in a full spreadsheet engine (~1.6 MB gzip). Lazy-load it so its
// chunk only downloads when a multi-row form is actually opened, keeping it out
// of the main bundle.
const UniverLedgerGrid = lazy(() => import('./UniverLedgerGrid'));

const { Text } = Typography;

interface SchemaField { field_name: string; field_alias?: string; required?: boolean; editable?: boolean; remark?: string; }

const BATCH_STATUS_COLOR: Record<string, string> = {
  draft: 'default', submitted: 'processing', approved: 'cyan', returned: 'warning',
  partially_returned: 'warning', written_back: 'success', partially_written_back: 'gold', failed: 'error',
};

export default function BatchFillPage() {
  const { t, i18n } = useTranslation();
  const { projectId, folderId, folders } = useProjectContext();

  const [forms, setForms] = useState<ProjectFormItem[]>([]);
  const [formId, setFormId] = useState<number | undefined>();
  const [form, setForm] = useState<ProjectFormItem | null>(null);
  const [targetFolder, setTargetFolder] = useState<number | undefined>(folderId);
  const [batch, setBatch] = useState<BatchItem | null>(null);
  const [report, setReport] = useState<BatchValidateReport | null>(null);
  const [loading, setLoading] = useState(false);
  const gridRef = useRef<UniverLedgerGridHandle>(null);

  const folderOptions = useMemo(() => folders.map(f => ({
    label: f.path === '/' ? f.folder_name : f.path, value: f.id,
  })), [folders]);

  const columns: LedgerColumn[] = useMemo(() => {
    const raw = (form?.form_schema as { fields?: SchemaField[] } | undefined)?.fields;
    if (!Array.isArray(raw)) return [];
    return raw.map(f => ({ field_name: f.field_name, field_alias: f.field_alias, required: f.required, remark: f.remark }));
  }, [form]);

  const fieldNotes = useMemo(() => columns.filter(c => c.remark), [columns]);

  const lang = i18n.language === 'en' ? 'en' : 'zh';

  // forms are project-scoped; do NOT filter by the current folder (the batch's
  // target folder is chosen separately below).
  const loadForms = useCallback(async () => {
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
    setFormId(id); setForm(null); setBatch(null); setReport(null);
    try {
      const res = await getProjectForm(id);
      setForm(res.data);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('batchFill.loadFormFailed'));
    }
  }, [t]);

  const toPayload = (rows: LedgerRow[]): BatchRowPayload[] => rows.map(r => {
    const { _key, ...data } = r;
    return { data, row_uid: _key };
  });

  const doSave = async () => {
    if (!formId) return;
    if (!targetFolder) { message.warning(t('batchFill.selectFolderFirst')); return; }
    const rows = gridRef.current?.getRows() ?? [];
    if (!rows.length) { message.warning(t('batchFill.addRowFirst')); return; }
    setLoading(true);
    try {
      const payload = toPayload(rows);
      const res = batch
        ? await saveBatchRows(batch.id, { rows: payload })
        : await createFormBatch(formId, { folder_id: targetFolder, rows: payload });
      setBatch(res.data); setReport(null);
      gridRef.current?.clearInvalid();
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
      // Map each invalid row to its offending field columns (cell-level highlight);
      // rows whose errors carry no field fall back to a whole-row highlight in the grid.
      const invalid = res.data.rows.filter(r => !r.valid).map(r => ({
        rowUid: r.row_uid,
        fields: (r.errors || [])
          .map(e => e.field || e.field_name || e.field_key)
          .filter((f): f is string => !!f),
      }));
      gridRef.current?.setInvalid(invalid);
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

  const canEdit = !batch || ['draft', 'returned', 'partially_returned'].includes(batch.status);
  const gridReady = formId !== undefined && form?.id === formId && columns.length > 0;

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

      {formId !== undefined && (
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
              <Button icon={<SaveOutlined />} onClick={doSave} loading={loading} disabled={!canEdit} size="small">{t('batchFill.saveDraft')}</Button>
              <Button icon={<CheckCircleOutlined />} onClick={doValidate} loading={loading} disabled={!batch} size="small">{t('batchFill.validate')}</Button>
              <Popconfirm title={t('batchFill.submitConfirm')} onConfirm={doSubmit} okText={t('batchFill.ok')} cancelText={t('batchFill.cancel')}>
                <Button type="primary" icon={<SendOutlined />} loading={loading} disabled={!batch || !canEdit} size="small">{t('batchFill.submit')}</Button>
              </Popconfirm>
            </Space>
          }
        >
          <Alert style={{ marginBottom: 8 }} type="info" showIcon message={t('batchFill.pasteHint')} />
          {fieldNotes.length > 0 && (
            <div style={{ marginBottom: 8, padding: '6px 12px', background: '#fafafa', border: '1px solid #f0f0f0', borderRadius: 4 }}>
              <Text strong style={{ marginRight: 8 }}>{t('batchFill.fieldNotes')}：</Text>
              {fieldNotes.map(c => (
                <Tag key={c.field_name} style={{ marginBottom: 4, whiteSpace: 'normal' }}>
                  {c.field_alias || c.field_name}：{c.remark}
                </Tag>
              ))}
            </div>
          )}
          {report && !report.valid && (
            <Alert style={{ marginBottom: 8 }} type="warning" showIcon
                   message={t('batchFill.someInvalid', { count: report.invalid })} />
          )}
          <Suspense fallback={<div style={{ height: 460, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin /></div>}>
            {gridReady
              ? <UniverLedgerGrid key={formId} ref={gridRef} columns={columns} headerGroups={form?.header_groups} lang={lang} height={460} readOnly={!canEdit} />
              : <div style={{ height: 460, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin /></div>}
          </Suspense>
        </Card>
      )}
    </div>
  );
}
