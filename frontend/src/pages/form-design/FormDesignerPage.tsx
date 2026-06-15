import { useEffect, useState, useCallback } from 'react';
import {
  Card, Table, Button, Select, Input, InputNumber, Switch, Space, message,
  Typography, Popconfirm, Tag, Alert,
} from 'antd';
import { PlusOutlined, ThunderboltOutlined, SaveOutlined, DeleteOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useProjectContext } from '../../context/ProjectContext';
import { listProjectForms, type ProjectFormItem } from '../../api/formFill';
import {
  getActiveDesign, createDesignVersion, activateDesignVersion,
  type DesignValidationRule,
} from '../../api/formDesign';

const { Title, Text } = Typography;

const FIELD_TYPES = ['string', 'number', 'date', 'datetime', 'enum', 'bool'];

interface FieldRow {
  key: string;          // react row key (stable)
  field_key: string;
  label: string;
  field_type: string;
  db_mapping_field: string;
  is_required: boolean;
  default_value: string;
  default_reuse_last: boolean;
  range_min: number | null;
  range_max: number | null;
  format_pattern: string;
  enum_values: string;  // comma-separated
}

let rowSeq = 0;
const emptyRow = (): FieldRow => ({
  key: `f${rowSeq++}`,
  field_key: '', label: '', field_type: 'string', db_mapping_field: '',
  is_required: false, default_value: '', default_reuse_last: false,
  range_min: null, range_max: null, format_pattern: '', enum_values: '',
});

export default function FormDesignerPage() {
  const { projectId, folderId } = useProjectContext();
  const [forms, setForms] = useState<ProjectFormItem[]>([]);
  const [formId, setFormId] = useState<number | undefined>();
  const [columns, setColumns] = useState<string[]>([]);
  const [fields, setFields] = useState<FieldRow[]>([]);
  const [activeVersionNo, setActiveVersionNo] = useState<number | null>(null);
  const [designMode, setDesignMode] = useState<string>('schema');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const loadForms = useCallback(async () => {
    try {
      const res = await listProjectForms({ project_id: projectId, folder_id: folderId });
      setForms(Array.isArray(res.data.items) ? res.data.items : []);
    } catch { /* ignore */ }
  }, [projectId, folderId]);

  useEffect(() => { loadForms(); }, [loadForms]);

  const selectForm = useCallback(async (id: number) => {
    setFormId(id);
    setLoading(true);
    try {
      const active = await getActiveDesign(id);
      setColumns(active.data.available_columns || []);
      setDesignMode(active.data.design_mode || 'schema');
      setActiveVersionNo(active.data.version?.version_no ?? null);
      // pre-populate from the active designer version if present
      const ruleByField = new Map<string, DesignValidationRule[]>();
      for (const r of active.data.validations || []) {
        if (!r.field_key) continue;
        ruleByField.set(r.field_key, [...(ruleByField.get(r.field_key) || []), r]);
      }
      setFields((active.data.fields || []).map(f => {
        const rules = ruleByField.get(f.field_key) || [];
        const range = rules.find(r => r.rule_type === 'range')?.config as { min?: number; max?: number } | undefined;
        const fmt = rules.find(r => r.rule_type === 'format')?.config as { pattern?: string } | undefined;
        const en = rules.find(r => r.rule_type === 'enum')?.config as { values?: unknown[] } | undefined;
        return {
          key: `f${rowSeq++}`,
          field_key: f.field_key, label: f.label || f.field_key, field_type: f.field_type || 'string',
          db_mapping_field: f.db_mapping_field, is_required: !!f.is_required,
          default_value: f.default_value || '', default_reuse_last: !!f.default_reuse_last,
          range_min: range?.min ?? null, range_max: range?.max ?? null,
          format_pattern: fmt?.pattern || '',
          enum_values: (en?.values || (f.enum_values as unknown[]) || []).join(','),
        };
      }));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '加载表单设计失败');
    } finally {
      setLoading(false);
    }
  }, []);

  const updateField = (key: string, patch: Partial<FieldRow>) => {
    setFields(prev => prev.map(f => (f.key === key ? { ...f, ...patch } : f)));
  };

  const initFromTable = () => {
    if (!columns.length) { message.info('该表单的纳管表暂无可用列'); return; }
    setFields(columns.map(c => ({ ...emptyRow(), field_key: c, label: c, db_mapping_field: c })));
  };

  const save = async () => {
    if (!formId) return;
    if (!fields.length) { message.warning('请至少添加一个字段'); return; }
    for (const f of fields) {
      if (!f.field_key.trim()) { message.error('字段 Key 不能为空'); return; }
      if (!f.db_mapping_field) { message.error(`字段 ${f.field_key} 必须映射物理列`); return; }
    }
    const keys = fields.map(f => f.field_key.trim());
    if (new Set(keys).size !== keys.length) { message.error('字段 Key 必须唯一'); return; }

    const validations: DesignValidationRule[] = [];
    for (const f of fields) {
      if (f.range_min !== null || f.range_max !== null) {
        validations.push({ field_key: f.field_key, rule_type: 'range', config: { min: f.range_min, max: f.range_max } });
      }
      if (f.format_pattern.trim()) {
        validations.push({ field_key: f.field_key, rule_type: 'format', config: { pattern: f.format_pattern.trim() } });
      }
      const enumVals = f.enum_values.split(',').map(s => s.trim()).filter(Boolean);
      if (enumVals.length) {
        validations.push({ field_key: f.field_key, rule_type: 'enum', config: { values: enumVals } });
      }
    }

    setSaving(true);
    try {
      const created = await createDesignVersion(formId, {
        fields: fields.map((f, idx) => ({
          field_key: f.field_key.trim(), label: f.label.trim() || f.field_key.trim(),
          field_type: f.field_type, db_mapping_field: f.db_mapping_field,
          default_value: f.default_value || null, default_reuse_last: f.default_reuse_last,
          enum_values: f.enum_values.split(',').map(s => s.trim()).filter(Boolean),
          display_order: idx, is_required: f.is_required,
        })),
        validations,
      });
      await activateDesignVersion(created.data.id);
      message.success(`已保存并激活设计版本 v${created.data.version_no}，表单切换为设计器模式`);
      await selectForm(formId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '保存表单设计失败');
    } finally {
      setSaving(false);
    }
  };

  const cols: ColumnsType<FieldRow> = [
    { title: '字段 Key', dataIndex: 'field_key', width: 140, render: (_, r) => (
      <Input size="small" value={r.field_key} placeholder="biz_code" onChange={e => updateField(r.key, { field_key: e.target.value })} /> ) },
    { title: '标签', dataIndex: 'label', width: 120, render: (_, r) => (
      <Input size="small" value={r.label} onChange={e => updateField(r.key, { label: e.target.value })} /> ) },
    { title: '类型', dataIndex: 'field_type', width: 110, render: (_, r) => (
      <Select size="small" style={{ width: '100%' }} value={r.field_type} options={FIELD_TYPES.map(t => ({ label: t, value: t }))} onChange={v => updateField(r.key, { field_type: v })} /> ) },
    { title: '映射物理列', dataIndex: 'db_mapping_field', width: 160, render: (_, r) => (
      <Select size="small" style={{ width: '100%' }} showSearch value={r.db_mapping_field || undefined} placeholder="选择列"
        options={columns.map(c => ({ label: c, value: c }))} onChange={v => updateField(r.key, { db_mapping_field: v })} /> ) },
    { title: '必填', dataIndex: 'is_required', width: 60, render: (_, r) => (
      <Switch size="small" checked={r.is_required} onChange={v => updateField(r.key, { is_required: v })} /> ) },
    { title: '默认值', dataIndex: 'default_value', width: 110, render: (_, r) => (
      <Input size="small" value={r.default_value} onChange={e => updateField(r.key, { default_value: e.target.value })} /> ) },
    { title: '复用上次', dataIndex: 'default_reuse_last', width: 70, render: (_, r) => (
      <Switch size="small" checked={r.default_reuse_last} onChange={v => updateField(r.key, { default_reuse_last: v })} /> ) },
    { title: '范围(min/max)', width: 150, render: (_, r) => (
      <Space.Compact size="small">
        <InputNumber size="small" style={{ width: 70 }} placeholder="min" value={r.range_min} onChange={v => updateField(r.key, { range_min: v })} />
        <InputNumber size="small" style={{ width: 70 }} placeholder="max" value={r.range_max} onChange={v => updateField(r.key, { range_max: v })} />
      </Space.Compact> ) },
    { title: '正则', dataIndex: 'format_pattern', width: 120, render: (_, r) => (
      <Input size="small" value={r.format_pattern} placeholder="^[A-Z]+$" onChange={e => updateField(r.key, { format_pattern: e.target.value })} /> ) },
    { title: '枚举(逗号分隔)', dataIndex: 'enum_values', width: 130, render: (_, r) => (
      <Input size="small" value={r.enum_values} placeholder="A,B,C" onChange={e => updateField(r.key, { enum_values: e.target.value })} /> ) },
    { title: '', width: 40, render: (_, r) => (
      <Popconfirm title="删除该字段?" onConfirm={() => setFields(prev => prev.filter(f => f.key !== r.key))}>
        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
      </Popconfirm> ) },
  ];

  return (
    <div>
      <Title level={4}>表单设计</Title>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <Text>表单：</Text>
          <Select
            style={{ width: 280 }} placeholder="选择要设计的填报表单" value={formId}
            options={forms.map(f => ({ label: `${f.form_name}（${f.table_alias || f.table_name || ''}）`, value: f.id }))}
            onChange={selectForm}
          />
          {formId && (
            <Tag color={designMode === 'designer' ? 'green' : 'default'}>
              {designMode === 'designer' ? `设计器模式 · 当前 v${activeVersionNo ?? '-'}` : '旧版 schema 模式'}
            </Tag>
          )}
        </Space>
      </Card>

      {formId && (
        <Card
          size="small"
          title="字段设计"
          extra={
            <Space>
              <Button size="small" icon={<ThunderboltOutlined />} onClick={initFromTable}>从纳管表初始化</Button>
              <Button size="small" icon={<PlusOutlined />} onClick={() => setFields(prev => [...prev, emptyRow()])}>添加字段</Button>
              <Button size="small" type="primary" icon={<SaveOutlined />} loading={saving} onClick={save} disabled={!fields.length}>
                保存并激活
              </Button>
            </Space>
          }
        >
          <Alert
            type="info" showIcon style={{ marginBottom: 12 }}
            message="每个字段必须映射一个物理列（8.5）。保存并激活后，该表单的填报提交将走字段规则引擎校验；未激活前仍按旧版 schema 行为。"
          />
          <Table<FieldRow>
            rowKey="key" size="small" loading={loading} columns={cols} dataSource={fields}
            pagination={false} scroll={{ x: 1280 }}
            locale={{ emptyText: '尚无字段，点击「从纳管表初始化」或「添加字段」' }}
          />
        </Card>
      )}
    </div>
  );
}
