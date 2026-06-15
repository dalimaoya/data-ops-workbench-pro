import { Alert, Checkbox, Col, DatePicker, Form, Input, InputNumber, Row, Select } from 'antd';
import dayjs from 'dayjs';

export interface FormSchemaField {
  field_name: string;
  field_alias?: string;
  db_data_type?: string;
  display_type?: string;
  required?: boolean;
  editable?: boolean;
  primary_key?: boolean;
  system_field?: boolean;
  enum_options?: Array<string | number | { label?: string; name?: string; value?: string | number }>;
  order_no?: number;
}

export interface FormSchema {
  version?: number;
  source?: string;
  fields?: FormSchemaField[];
}

interface FormSchemaRendererProps {
  schema?: FormSchema | null;
  disabled?: boolean;
  namePrefix?: Array<string | number>;
}

const DATE_FORMAT = 'YYYY-MM-DD';

function getFields(schema?: FormSchema | null) {
  return (schema?.fields || [])
    .filter(field => field?.field_name && field.editable !== false && !field.system_field)
    .sort((a, b) => Number(a.order_no || 0) - Number(b.order_no || 0));
}

function isNumberField(field: FormSchemaField) {
  const dataType = `${field.db_data_type || ''}`.toLowerCase();
  const displayType = `${field.display_type || ''}`.toLowerCase();
  return ['number', 'input_number'].includes(displayType)
    || ['int', 'decimal', 'numeric', 'float', 'double', 'real'].some(token => dataType.includes(token));
}

function isDateField(field: FormSchemaField) {
  const dataType = `${field.db_data_type || ''}`.toLowerCase();
  const displayType = `${field.display_type || ''}`.toLowerCase();
  return ['date', 'datetime'].includes(displayType) || dataType.includes('date') || dataType.includes('time');
}

function isBooleanField(field: FormSchemaField) {
  const dataType = `${field.db_data_type || ''}`.toLowerCase();
  const displayType = `${field.display_type || ''}`.toLowerCase();
  return ['boolean', 'switch', 'checkbox'].includes(displayType) || dataType.includes('bool');
}

function isTextareaField(field: FormSchemaField) {
  const dataType = `${field.db_data_type || ''}`.toLowerCase();
  const displayType = `${field.display_type || ''}`.toLowerCase();
  return ['textarea', 'long_text'].includes(displayType) || dataType === 'text' || dataType.includes('clob');
}

function enumOptions(field: FormSchemaField) {
  return (field.enum_options || []).map(item => {
    if (typeof item === 'object') {
      const value = item.value ?? item.label ?? item.name ?? '';
      return { label: item.label ?? item.name ?? String(value), value };
    }
    return { label: String(item), value: item };
  }).filter(item => item.value !== '');
}

function fieldPath(prefix: Array<string | number>, fieldName: string) {
  return [...prefix, fieldName];
}

function renderControl(field: FormSchemaField, disabled?: boolean) {
  const options = enumOptions(field);
  if (options.length) {
    return <Select allowClear showSearch optionFilterProp="label" options={options} disabled={disabled} />;
  }
  if (isBooleanField(field)) {
    return <Checkbox disabled={disabled}>是</Checkbox>;
  }
  if (isDateField(field)) {
    return <DatePicker style={{ width: '100%' }} disabled={disabled} />;
  }
  if (isNumberField(field)) {
    return <InputNumber style={{ width: '100%' }} disabled={disabled} />;
  }
  if (isTextareaField(field)) {
    return <Input.TextArea rows={3} disabled={disabled} />;
  }
  return <Input disabled={disabled} />;
}

export function extractSchemaFormData(rawValues: Record<string, any>, schema?: FormSchema | null) {
  const fields = getFields(schema);
  const source = rawValues?.data || {};
  const result: Record<string, unknown> = {};
  fields.forEach(field => {
    const value = source[field.field_name];
    if (value !== undefined && value !== '') {
      result[field.field_name] = value;
    } else if (field.required) {
      result[field.field_name] = null;
    }
  });
  return result;
}

export default function FormSchemaRenderer({
  schema,
  disabled = false,
  namePrefix = ['data'],
}: FormSchemaRendererProps) {
  const fields = getFields(schema);
  if (!fields.length) {
    return <Alert type="warning" showIcon message="当前表单没有可填写字段" />;
  }
  return (
    <Row gutter={[12, 0]}>
      {fields.map(field => {
        const rules = field.required ? [{ required: true, message: `请填写${field.field_alias || field.field_name}` }] : [];
        const commonProps = {
          key: field.field_name,
          label: field.field_alias || field.field_name,
          name: fieldPath(namePrefix, field.field_name),
          rules,
        };
        if (isBooleanField(field)) {
          return (
            <Col span={12} key={field.field_name}>
              <Form.Item {...commonProps} valuePropName="checked">
                {renderControl(field, disabled)}
              </Form.Item>
            </Col>
          );
        }
        if (isDateField(field)) {
          return (
            <Col span={12} key={field.field_name}>
              <Form.Item
                {...commonProps}
                getValueProps={(value) => ({ value: value ? dayjs(String(value)) : null })}
                normalize={(value) => (value ? value.format(DATE_FORMAT) : null)}
              >
                {renderControl(field, disabled)}
              </Form.Item>
            </Col>
          );
        }
        return (
          <Col span={isTextareaField(field) ? 24 : 12} key={field.field_name}>
            <Form.Item {...commonProps}>
              {renderControl(field, disabled)}
            </Form.Item>
          </Col>
        );
      })}
    </Row>
  );
}
