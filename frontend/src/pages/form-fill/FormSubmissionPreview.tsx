import { Alert, Descriptions, Space, Table, Tag, Typography } from 'antd';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { FormSchema } from './FormSchemaRenderer';

const { Text } = Typography;

interface PreviewField {
  field_name: string;
  field_alias?: string;
  db_data_type?: string;
  required?: boolean;
  editable?: boolean;
  submitted?: boolean;
  value?: unknown;
  status?: string;
}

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
    fields?: PreviewField[];
    period_audit?: PeriodAudit;
    writeback_preview?: {
      mode?: string;
      will_write?: boolean;
      can_writeback?: boolean;
      operation_type?: string;
      risk_level?: string;
      target?: {
        table_name?: string;
        table_alias?: string;
        primary_key_fields?: string[];
      };
      summary?: Record<string, unknown>;
      missing_primary_key_fields?: string[];
      auto_generated_primary_key_fields?: string[];
      backup?: {
        backup_version_no?: string;
        backup_table_name?: string;
        record_count?: number;
        writeback_batch_no?: string;
      };
      executed?: {
        status?: string;
        inserted_row_count?: number;
        updated_row_count?: number;
        finished_at?: string;
      };
      period_audit?: PeriodAudit;
    };
  } | null;
  validation?: {
    valid?: boolean;
    errors?: Array<{ message?: string; field_alias?: string; field_name?: string }>;
    warnings?: Array<{ message?: string; field_alias?: string; field_name?: string }>;
    summary?: Record<string, unknown>;
  } | null;
}

function valueText(value: unknown, t: TFunction) {
  if (value === null || value === undefined || value === '') return '-';
  if (typeof value === 'boolean') return value ? t('formSubmissionPreview.yes') : t('formSubmissionPreview.no');
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function statusTag(status: string | undefined, t: TFunction) {
  if (status === 'editable') return <Tag color="green">{t('formSubmissionPreview.statusFilled')}</Tag>;
  if (status === 'readonly') return <Tag color="orange">{t('formSubmissionPreview.statusReadonly')}</Tag>;
  if (status === 'unknown') return <Tag color="red">{t('formSubmissionPreview.statusUnknown')}</Tag>;
  return <Tag>{t('formSubmissionPreview.statusEmpty')}</Tag>;
}

function fieldsFromSchema(schema?: FormSchema | null, data?: Record<string, unknown> | null): PreviewField[] {
  return (schema?.fields || []).map(field => {
    const submitted = Boolean(data && Object.prototype.hasOwnProperty.call(data, field.field_name));
    const value = data?.[field.field_name];
    return {
      field_name: field.field_name,
      field_alias: field.field_alias,
      db_data_type: field.db_data_type,
      required: field.required,
      editable: field.editable,
      submitted,
      value,
      status: submitted && value !== undefined && value !== null && value !== '' ? 'editable' : 'empty',
    };
  });
}

export default function FormSubmissionPreview({
  data,
  schema,
  diff,
  validation,
}: FormSubmissionPreviewProps) {
  const { t } = useTranslation();
  const fields = diff?.fields?.length ? diff.fields : fieldsFromSchema(schema, data);
  const summary = diff?.summary || validation?.summary || {};
  const writeback = diff?.writeback_preview;
  const periodAudit = writeback?.period_audit || diff?.period_audit;
  const errors = validation?.errors || [];
  const warnings = validation?.warnings || [];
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
      <Descriptions size="small" bordered column={3}>
        <Descriptions.Item label={t('formSubmissionPreview.fieldCount')}>{String(summary.field_count ?? fields.length)}</Descriptions.Item>
        <Descriptions.Item label={t('formSubmissionPreview.filledFields')}>{String(summary.submitted_field_count ?? summary.filled_count ?? 0)}</Descriptions.Item>
        <Descriptions.Item label={t('formSubmissionPreview.requiredMissing')}>{String(summary.error_count ?? errors.length)}</Descriptions.Item>
      </Descriptions>
      {periodAudit ? (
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
      {writeback ? (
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
      <Table
        rowKey="field_name"
        size="small"
        pagination={false}
        dataSource={fields}
        columns={[
          {
            title: t('formSubmissionPreview.columnField'),
            dataIndex: 'field_alias',
            key: 'field_alias',
            width: 180,
            render: (_: unknown, record: PreviewField) => (
              <Space direction="vertical" size={0}>
                <Text>{record.field_alias || record.field_name}</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>{record.field_name}</Text>
              </Space>
            ),
          },
          {
            title: t('formSubmissionPreview.columnType'),
            dataIndex: 'db_data_type',
            key: 'db_data_type',
            width: 110,
            render: (value?: string) => value || '-',
          },
          {
            title: t('formSubmissionPreview.columnStatus'),
            dataIndex: 'status',
            key: 'status',
            width: 110,
            render: (status?: string) => statusTag(status, t),
          },
          {
            title: t('formSubmissionPreview.columnValue'),
            dataIndex: 'value',
            key: 'value',
            render: (value: unknown) => valueText(value, t),
          },
        ]}
        scroll={{ x: 680, y: 280 }}
      />
    </Space>
  );
}
