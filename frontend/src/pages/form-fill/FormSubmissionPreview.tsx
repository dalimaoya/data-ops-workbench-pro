import { Suspense, lazy, useMemo } from 'react';
import { Alert, Descriptions, Space, Spin } from 'antd';
import { useTranslation } from 'react-i18next';
import type { FormSchema } from './FormSchemaRenderer';
import type { LedgerColumn, LedgerRow } from './UniverLedgerGrid';

// Univer carries a heavy engine; lazy-load so it stays in its own chunk (shared
// with the batch grid) and never bloats this page's main bundle.
const UniverLedgerGrid = lazy(() => import('./UniverLedgerGrid'));

interface PeriodAudit {
  audit_stage?: string;
  activity_at?: string;
  submission_period_label?: string;
  task_current_period_label?: string;
  is_backfill?: boolean;
  warning?: string | null;
  captured_at?: string;
}

interface FormSubmissionPreviewProps {
  data?: Record<string, unknown> | null;
  schema?: FormSchema | null;
  diff?: {
    summary?: Record<string, unknown>;
    fields?: Array<{ field_name: string; field_alias?: string }>;
    period_audit?: PeriodAudit;
    writeback_preview?: {
      mode?: string;
      will_write?: boolean;
      can_writeback?: boolean;
      operation_type?: string;
      risk_level?: string;
      target?: { table_name?: string; table_alias?: string; primary_key_fields?: string[] };
      summary?: Record<string, unknown>;
      missing_primary_key_fields?: string[];
      auto_generated_primary_key_fields?: string[];
      backup?: { backup_version_no?: string; backup_table_name?: string; record_count?: number; writeback_batch_no?: string };
      executed?: { status?: string; inserted_row_count?: number; updated_row_count?: number; finished_at?: string };
      period_audit?: PeriodAudit;
    };
  } | null;
  validation?: {
    valid?: boolean;
    errors?: Array<{ message?: string; field_alias?: string; field_name?: string }>;
    warnings?: Array<{ message?: string; field_alias?: string; field_name?: string }>;
    summary?: Record<string, unknown>;
  } | null;
  /** Show the DB/ops blocks (field stats, period audit, writeback dry-run). Off for
   *  the filler's record view; on for the reviewer modal. */
  showTechnical?: boolean;
}

function cellText(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? '✓' : '';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

export default function FormSubmissionPreview({
  data,
  schema,
  diff,
  validation,
  showTechnical = false,
}: FormSubmissionPreviewProps) {
  const { t, i18n } = useTranslation();
  const summary = diff?.summary || validation?.summary || {};
  const writeback = diff?.writeback_preview;
  const periodAudit = writeback?.period_audit || diff?.period_audit;
  const errors = validation?.errors || [];
  const warnings = validation?.warnings || [];
  const lang = i18n.language === 'en' ? 'en' : 'zh';

  // Excel-like view: columns from the form schema (business aliases), one value row
  // keyed by field_name. Fall back to the data's own keys when no schema is present.
  const columns: LedgerColumn[] = useMemo(() => {
    const fields = schema?.fields;
    if (Array.isArray(fields) && fields.length) {
      return fields.map(f => ({ field_name: f.field_name, field_alias: f.field_alias, required: f.required }));
    }
    return Object.keys(data || {}).map(k => ({ field_name: k, field_alias: k }));
  }, [schema, data]);

  const rows: LedgerRow[] = useMemo(() => {
    const row: LedgerRow = { _key: 'r0' };
    columns.forEach(c => { row[c.field_name] = cellText((data || {})[c.field_name]); });
    return [row];
  }, [columns, data]);

  const periodAuditText = periodAudit
    ? [
        t('formSubmissionPreview.submissionPeriodLine', { value: periodAudit.submission_period_label || '-' }),
        t('formSubmissionPreview.currentPeriodLine', { value: periodAudit.task_current_period_label || '-' }),
        t('formSubmissionPreview.stageLine', { value: periodAudit.audit_stage || '-' }),
      ].join('；')
    : '';

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert
        type={validation?.valid === false ? 'error' : warnings.length ? 'warning' : 'success'}
        showIcon
        message={validation?.valid === false ? t('formSubmissionPreview.validationFailed') : warnings.length ? t('formSubmissionPreview.hasConfirmItems') : t('formSubmissionPreview.validationPassed')}
        description={[
          ...errors.map(item => item.message),
          ...warnings.map(item => item.message),
        ].filter(Boolean).join('；') || t('formSubmissionPreview.fieldPreviewGenerated')}
      />

      {/* Excel-like record view (business aliases as header, value row below) */}
      {columns.length > 0 && (
        <Suspense fallback={<div style={{ height: 110, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin /></div>}>
          <UniverLedgerGrid columns={columns} initialRows={rows} lang={lang} readOnly bare extraRows={0} height={Math.min(360, 64 + rows.length * 28)} />
        </Suspense>
      )}

      {showTechnical && (
        <Descriptions size="small" bordered column={3}>
          <Descriptions.Item label={t('formSubmissionPreview.fieldCount')}>{String(summary.field_count ?? columns.length)}</Descriptions.Item>
          <Descriptions.Item label={t('formSubmissionPreview.filledFields')}>{String(summary.submitted_field_count ?? summary.filled_count ?? 0)}</Descriptions.Item>
          <Descriptions.Item label={t('formSubmissionPreview.requiredMissing')}>{String(summary.error_count ?? errors.length)}</Descriptions.Item>
        </Descriptions>
      )}

      {showTechnical && periodAudit ? (
        <>
          <Alert
            type={periodAudit.is_backfill ? 'warning' : 'info'}
            showIcon
            message={periodAudit.is_backfill ? t('formSubmissionPreview.backfillAuditRecorded') : t('formSubmissionPreview.periodAuditRecorded')}
            description={periodAudit.warning || periodAuditText}
          />
          <Descriptions size="small" bordered column={3}>
            <Descriptions.Item label={t('formSubmissionPreview.backfillFlag')}>{periodAudit.is_backfill ? t('formSubmissionPreview.yes') : t('formSubmissionPreview.no')}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.submissionPeriod')}>{periodAudit.submission_period_label || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.currentPeriod')}>{periodAudit.task_current_period_label || '-'}</Descriptions.Item>
          </Descriptions>
        </>
      ) : null}

      {showTechnical && writeback ? (
        <>
          <Alert
            type={writeback.can_writeback ? 'info' : 'warning'}
            showIcon
            message={t('formSubmissionPreview.writebackDryRun')}
            description={writeback.can_writeback ? t('formSubmissionPreview.writebackDryRunDone') : t('formSubmissionPreview.writebackBlocked')}
          />
          <Descriptions size="small" bordered column={2}>
            <Descriptions.Item label={t('formSubmissionPreview.targetTable')}>{writeback.target?.table_alias || writeback.target?.table_name || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.operationDecision')}>{writeback.operation_type || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.candidateFields')}>{String(writeback.summary?.writable_field_count ?? 0)}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.missingPrimaryKey')}>{(writeback.missing_primary_key_fields || []).join(', ') || t('formSubmissionPreview.none')}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.autoPrimaryKey')}>{(writeback.auto_generated_primary_key_fields || []).join(', ') || t('formSubmissionPreview.none')}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.generateBackup')}>{writeback.summary?.requires_backup ? t('formSubmissionPreview.required') : t('formSubmissionPreview.notRequired')}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.realWrite')}>{writeback.will_write ? t('formSubmissionPreview.willWrite') : t('formSubmissionPreview.willNotWrite')}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.backupVersion')}>{writeback.backup?.backup_version_no || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.backupTable')}>{writeback.backup?.backup_table_name || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.executeStatus')}>{writeback.executed?.status || '-'}</Descriptions.Item>
            <Descriptions.Item label={t('formSubmissionPreview.affectedRows')}>{String((writeback.executed?.inserted_row_count || 0) + (writeback.executed?.updated_row_count || 0))}</Descriptions.Item>
          </Descriptions>
        </>
      ) : null}
    </Space>
  );
}
