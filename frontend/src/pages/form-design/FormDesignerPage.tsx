import { useEffect, useState, useCallback } from 'react';
import {
  Card, Table, Button, Select, Input, InputNumber, Switch, Space, message,
  Typography, Popconfirm, Tag, Alert,
} from 'antd';
import { PlusOutlined, ThunderboltOutlined, SaveOutlined, DeleteOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import type { ColumnsType } from 'antd/es/table';
import { useProjectContext } from '../../context/ProjectContext';
import { listProjectForms, type ProjectFormItem } from '../../api/formFill';
import {
  getActiveDesign, createDesignVersion, activateDesignVersion,
  type DesignValidationRule,
} from '../../api/formDesign';

const { Title, Text } = Typography;

const FIELD_TYPES = ['string', 'number', 'date', 'datetime', 'enum', 'bool'];

// A designed column = what the filler sees (label) bound to one data field (field_key).
// We no longer expose a separate "map to physical column" control: the field IS the
// column, and db_mapping_field is derived = field_key on save. This keeps the designer
// filler-facing (业务语言) instead of feeling like a DB-table editor.
interface FieldRow {
  key: string;          // react row key (stable)
  field_key: string;    // the bound data column (from the form's available columns)
  label: string;        // 显示名 — what the filler sees
  field_type: string;
  is_required: boolean;
  default_value: string;
  default_reuse_last: boolean;
  range_min: number | null;
  range_max: number | null;
  format_pattern: string;
  enum_values: string;  // comma-separated
  remark: string;       // 口径/说明 shown to fillers
  group: string;        // 表头分组 — parent header label (consecutive same-label cols merge)
}

let rowSeq = 0;
const emptyRow = (): FieldRow => ({
  key: `f${rowSeq++}`,
  field_key: '', label: '', field_type: 'string',
  is_required: false, default_value: '', default_reuse_last: false,
  range_min: null, range_max: null, format_pattern: '', enum_values: '', remark: '', group: '',
});

export default function FormDesignerPage() {
  const { t } = useTranslation();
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
      // expand saved header groups onto each field (column order == display_order)
      const groupByIndex: string[] = [];
      for (const g of active.data.design?.headerGroups || []) {
        for (let k = 0; k < (g.span || 0); k++) groupByIndex.push(g.label || '');
      }
      setFields((active.data.fields || []).map((f, idx) => {
        const rules = ruleByField.get(f.field_key) || [];
        const range = rules.find(r => r.rule_type === 'range')?.config as { min?: number; max?: number } | undefined;
        const fmt = rules.find(r => r.rule_type === 'format')?.config as { pattern?: string } | undefined;
        const en = rules.find(r => r.rule_type === 'enum')?.config as { values?: unknown[] } | undefined;
        return {
          key: `f${rowSeq++}`,
          field_key: f.field_key, label: f.label || f.field_key, field_type: f.field_type || 'string',
          is_required: !!f.is_required,
          default_value: f.default_value || '', default_reuse_last: !!f.default_reuse_last,
          range_min: range?.min ?? null, range_max: range?.max ?? null,
          format_pattern: fmt?.pattern || '',
          enum_values: (en?.values || (f.enum_values as unknown[]) || []).join(','),
          remark: f.remark || '',
          group: groupByIndex[idx] || '',
        };
      }));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('formDesign.loadDesignFailed'));
    } finally {
      setLoading(false);
    }
  }, []);

  const updateField = (key: string, patch: Partial<FieldRow>) => {
    setFields(prev => prev.map(f => (f.key === key ? { ...f, ...patch } : f)));
  };

  const initFromTable = () => {
    if (!columns.length) { message.info(t('formDesign.noColumnsAvailable')); return; }
    setFields(columns.map(c => ({ ...emptyRow(), field_key: c, label: c })));
  };

  const save = async () => {
    if (!formId) return;
    if (!fields.length) { message.warning(t('formDesign.addAtLeastOneField')); return; }
    for (const f of fields) {
      if (!f.field_key.trim()) { message.error(t('formDesign.fieldMustBindColumn', { label: f.label || '' })); return; }
    }
    const keys = fields.map(f => f.field_key.trim());
    if (new Set(keys).size !== keys.length) { message.error(t('formDesign.fieldKeyUnique')); return; }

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

    // build merged-header bands from consecutive same-label groups (P-C2 ④);
    // empty-label runs are kept so column alignment is preserved on reload.
    const headerGroups: { label: string; span: number }[] = [];
    for (const f of fields) {
      const label = f.group.trim();
      const last = headerGroups[headerGroups.length - 1];
      if (last && last.label === label) last.span += 1;
      else headerGroups.push({ label, span: 1 });
    }
    const design = headerGroups.some(g => g.label) ? { headerGroups } : {};

    setSaving(true);
    try {
      const created = await createDesignVersion(formId, {
        fields: fields.map((f, idx) => ({
          field_key: f.field_key.trim(), label: f.label.trim() || f.field_key.trim(),
          field_type: f.field_type, db_mapping_field: f.field_key.trim(),  // field IS the column
          default_value: f.default_value || null, default_reuse_last: f.default_reuse_last,
          enum_values: f.enum_values.split(',').map(s => s.trim()).filter(Boolean),
          display_order: idx, is_required: f.is_required,
          remark: f.remark.trim() || null,
        })),
        validations,
        design,
      });
      await activateDesignVersion(created.data.id);
      message.success(t('formDesign.saveActivateSuccess', { version_no: created.data.version_no }));
      await selectForm(formId);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('formDesign.saveDesignFailed'));
    } finally {
      setSaving(false);
    }
  };

  const TYPE_LABEL: Record<string, string> = {
    string: t('formDesign.ftString'), number: t('formDesign.ftNumber'), date: t('formDesign.ftDate'),
    datetime: t('formDesign.ftDatetime'), enum: t('formDesign.ftEnum'), bool: t('formDesign.ftBool'),
  };
  const cols: ColumnsType<FieldRow> = [
    { title: t('formDesign.colLabel'), dataIndex: 'label', width: 160, render: (_, r) => (
      <Input size="small" value={r.label} placeholder={t('formDesign.colLabelPh')} onChange={e => updateField(r.key, { label: e.target.value })} /> ) },
    { title: t('formDesign.colDataColumn'), dataIndex: 'field_key', width: 160, render: (_, r) => (
      <Select size="small" style={{ width: '100%' }} showSearch value={r.field_key || undefined} placeholder={t('formDesign.selectColumn')}
        options={columns.map(c => ({ label: c, value: c }))} onChange={v => updateField(r.key, { field_key: v })} /> ) },
    { title: t('formDesign.colType'), dataIndex: 'field_type', width: 110, render: (_, r) => (
      <Select size="small" style={{ width: '100%' }} value={r.field_type} options={FIELD_TYPES.map(ft => ({ label: TYPE_LABEL[ft] || ft, value: ft }))} onChange={v => updateField(r.key, { field_type: v })} /> ) },
    { title: t('formDesign.colRequired'), dataIndex: 'is_required', width: 60, render: (_, r) => (
      <Switch size="small" checked={r.is_required} onChange={v => updateField(r.key, { is_required: v })} /> ) },
    { title: t('formDesign.colDefaultValue'), dataIndex: 'default_value', width: 110, render: (_, r) => (
      <Input size="small" value={r.default_value} onChange={e => updateField(r.key, { default_value: e.target.value })} /> ) },
    { title: t('formDesign.colReuseLast'), dataIndex: 'default_reuse_last', width: 70, render: (_, r) => (
      <Switch size="small" checked={r.default_reuse_last} onChange={v => updateField(r.key, { default_reuse_last: v })} /> ) },
    { title: t('formDesign.colRange'), width: 150, render: (_, r) => (
      <Space.Compact size="small">
        <InputNumber size="small" style={{ width: 70 }} placeholder="min" value={r.range_min} onChange={v => updateField(r.key, { range_min: v })} />
        <InputNumber size="small" style={{ width: 70 }} placeholder="max" value={r.range_max} onChange={v => updateField(r.key, { range_max: v })} />
      </Space.Compact> ) },
    { title: t('formDesign.colRegex'), dataIndex: 'format_pattern', width: 120, render: (_, r) => (
      <Input size="small" value={r.format_pattern} placeholder="^[A-Z]+$" onChange={e => updateField(r.key, { format_pattern: e.target.value })} /> ) },
    { title: t('formDesign.colEnum'), dataIndex: 'enum_values', width: 130, render: (_, r) => (
      <Input size="small" value={r.enum_values} placeholder="A,B,C" onChange={e => updateField(r.key, { enum_values: e.target.value })} /> ) },
    { title: t('formDesign.colRemark'), dataIndex: 'remark', width: 180, render: (_, r) => (
      <Input size="small" value={r.remark} placeholder={t('formDesign.colRemarkPh')} onChange={e => updateField(r.key, { remark: e.target.value })} /> ) },
    { title: t('formDesign.colGroup'), dataIndex: 'group', width: 130, render: (_, r) => (
      <Input size="small" value={r.group} placeholder={t('formDesign.colGroupPh')} onChange={e => updateField(r.key, { group: e.target.value })} /> ) },
    { title: '', width: 40, render: (_, r) => (
      <Popconfirm title={t('formDesign.deleteFieldConfirm')} onConfirm={() => setFields(prev => prev.filter(f => f.key !== r.key))}>
        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
      </Popconfirm> ) },
  ];

  return (
    <div>
      <Title level={4}>{t('formDesign.pageTitle')}</Title>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <Text>{t('formDesign.formLabel')}</Text>
          <Select
            style={{ width: 280 }} placeholder={t('formDesign.selectFormPlaceholder')} value={formId}
            options={forms.map(f => ({ label: `${f.form_name}（${f.table_alias || f.table_name || ''}）`, value: f.id }))}
            onChange={selectForm}
          />
          {formId && (
            <Tag color={designMode === 'designer' ? 'green' : 'default'}>
              {designMode === 'designer' ? t('formDesign.designerModeTag', { version: activeVersionNo ?? '-' }) : t('formDesign.legacySchemaMode')}
            </Tag>
          )}
        </Space>
      </Card>

      {formId && (
        <Card
          size="small"
          title={t('formDesign.fieldDesignTitle')}
          extra={
            <Space>
              <Button size="small" icon={<ThunderboltOutlined />} onClick={initFromTable}>{t('formDesign.initFromTable')}</Button>
              <Button size="small" icon={<PlusOutlined />} onClick={() => setFields(prev => [...prev, emptyRow()])}>{t('formDesign.addField')}</Button>
              <Button size="small" type="primary" icon={<SaveOutlined />} loading={saving} onClick={save} disabled={!fields.length}>
                {t('formDesign.saveActivate')}
              </Button>
            </Space>
          }
        >
          <Alert
            type="info" showIcon style={{ marginBottom: 12 }}
            message={t('formDesign.designerHint')}
          />
          <Table<FieldRow>
            rowKey="key" size="small" loading={loading} columns={cols} dataSource={fields}
            pagination={false} scroll={{ x: 1590 }}
            locale={{ emptyText: t('formDesign.emptyFields') }}
          />
        </Card>
      )}
    </div>
  );
}
