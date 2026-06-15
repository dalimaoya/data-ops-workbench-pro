import { Alert, Descriptions, Space, Table, Tag, Typography } from 'antd';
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

function valueText(value: unknown) {
  if (value === null || value === undefined || value === '') return '-';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function statusTag(status?: string) {
  if (status === 'editable') return <Tag color="green">已填写</Tag>;
  if (status === 'readonly') return <Tag color="orange">只读字段</Tag>;
  if (status === 'unknown') return <Tag color="red">未识别</Tag>;
  return <Tag>未填写</Tag>;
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
  const fields = diff?.fields?.length ? diff.fields : fieldsFromSchema(schema, data);
  const summary = diff?.summary || validation?.summary || {};
  const writeback = diff?.writeback_preview;
  const periodAudit = writeback?.period_audit || diff?.period_audit;
  const errors = validation?.errors || [];
  const warnings = validation?.warnings || [];
  const periodAuditText = periodAudit
    ? [
        `提交周期：${periodAudit.submission_period_label || '-'}`,
        `当前周期：${periodAudit.task_current_period_label || '-'}`,
        `阶段：${periodAudit.audit_stage || '-'}`,
      ].join('；')
    : '';

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert
        type={validation?.valid === false ? 'error' : warnings.length ? 'warning' : 'success'}
        showIcon
        message={validation?.valid === false ? '校验未通过' : warnings.length ? '存在需确认项' : '校验通过'}
        description={[
          ...errors.map(item => item.message),
          ...warnings.map(item => item.message),
        ].filter(Boolean).join('；') || '当前提交已生成字段级预览。'}
      />
      <Descriptions size="small" bordered column={3}>
        <Descriptions.Item label="字段数">{String(summary.field_count ?? fields.length)}</Descriptions.Item>
        <Descriptions.Item label="已填字段">{String(summary.submitted_field_count ?? summary.filled_count ?? 0)}</Descriptions.Item>
        <Descriptions.Item label="必填缺失">{String(summary.error_count ?? errors.length)}</Descriptions.Item>
      </Descriptions>
      {periodAudit ? (
        <>
          <Alert
            type={periodAudit.is_backfill ? 'warning' : 'info'}
            showIcon
            message={periodAudit.is_backfill ? '补填审计已记录' : '周期审计已记录'}
            description={periodAudit.warning || periodAuditText}
          />
          <Descriptions size="small" bordered column={3}>
            <Descriptions.Item label="补填标记">{periodAudit.is_backfill ? '是' : '否'}</Descriptions.Item>
            <Descriptions.Item label="提交周期">{periodAudit.submission_period_label || '-'}</Descriptions.Item>
            <Descriptions.Item label="当前周期">{periodAudit.task_current_period_label || '-'}</Descriptions.Item>
          </Descriptions>
        </>
      ) : null}
      {writeback ? (
        <>
          <Alert
            type={writeback.can_writeback ? 'info' : 'warning'}
            showIcon
            message="回写预演"
            description={writeback.can_writeback ? '已生成回写前预演；当前不会写入真实表。' : '当前提交还不能直接回写，请先处理缺失主键或配置限制。'}
          />
          <Descriptions size="small" bordered column={2}>
            <Descriptions.Item label="目标表">{writeback.target?.table_alias || writeback.target?.table_name || '-'}</Descriptions.Item>
            <Descriptions.Item label="操作判断">{writeback.operation_type || '-'}</Descriptions.Item>
            <Descriptions.Item label="候选字段">{String(writeback.summary?.writable_field_count ?? 0)}</Descriptions.Item>
            <Descriptions.Item label="缺失主键">{(writeback.missing_primary_key_fields || []).join(', ') || '无'}</Descriptions.Item>
            <Descriptions.Item label="自增主键">{(writeback.auto_generated_primary_key_fields || []).join(', ') || '无'}</Descriptions.Item>
            <Descriptions.Item label="生成备份">{writeback.summary?.requires_backup ? '需要' : '不需要'}</Descriptions.Item>
            <Descriptions.Item label="真实写入">{writeback.will_write ? '会写入' : '不会写入'}</Descriptions.Item>
            <Descriptions.Item label="备份版本">{writeback.backup?.backup_version_no || '-'}</Descriptions.Item>
            <Descriptions.Item label="备份表">{writeback.backup?.backup_table_name || '-'}</Descriptions.Item>
            <Descriptions.Item label="执行状态">{writeback.executed?.status || '-'}</Descriptions.Item>
            <Descriptions.Item label="影响行数">{String((writeback.executed?.inserted_row_count || 0) + (writeback.executed?.updated_row_count || 0))}</Descriptions.Item>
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
            title: '字段',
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
            title: '类型',
            dataIndex: 'db_data_type',
            key: 'db_data_type',
            width: 110,
            render: (value?: string) => value || '-',
          },
          {
            title: '状态',
            dataIndex: 'status',
            key: 'status',
            width: 110,
            render: statusTag,
          },
          {
            title: '填报值',
            dataIndex: 'value',
            key: 'value',
            render: valueText,
          },
        ]}
        scroll={{ x: 680, y: 280 }}
      />
    </Space>
  );
}
