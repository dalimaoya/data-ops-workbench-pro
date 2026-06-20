import { useEffect, useMemo, useState } from 'react';
import { Drawer, Table, Tag, Space, Button, Input, InputNumber, Switch, Select, Popover, Typography, Alert, Skeleton, App } from 'antd';
import { SaveOutlined, DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchFormDesign, fetchAvailableColumns, saveFormDesign } from '../../api';
import type { DesignField, DesignFieldInput, DesignValidationInput, FormItem } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '保存失败';
// console field_type → 后端逻辑类型(text→string,其余同名)。
const FIELD_TYPE: Record<string, string> = { enum: 'enum', number: 'number', date: 'date', text: 'string' };

const STORAGE: Record<string, string> = { managed: '回写已纳管业务表', collect: '平台采集库自建表', create: '新建表' };
const TYPE_OPTS = [
  { value: 'text', label: '文本' }, { value: 'number', label: '数字' }, { value: 'amount', label: '金额' },
  { value: 'date', label: '日期' }, { value: 'enum', label: '枚举' },
];
const TYPE_LABEL: Record<string, string> = { text: '文本', number: '数字', amount: '金额', date: '日期', enum: '枚举' };

type Rule = { enumValues?: string; min?: number | null; max?: number | null; maxLen?: number | null; pattern?: string };
type DField = DesignField & { _rule?: Rule; _custom?: boolean };
let fSeq = 0;

function ruleKind(t: string): 'enum' | 'number' | 'date' | 'text' {
  const s = t.toLowerCase();
  if (s.includes('enum')) return 'enum';
  if (/int|decimal|number|amount|float|double|numeric/.test(s)) return 'number';
  if (s.includes('date') || s.includes('time')) return 'date';
  return 'text';
}
function ruleSummary(f: DField): string {
  const r = f._rule ?? {};
  const p: string[] = [];
  if (r.enumValues) p.push('枚举');
  if (r.min != null || r.max != null) p.push('范围');
  if (r.maxLen != null) p.push('长度');
  if (r.pattern) p.push('格式');
  return p.length ? p.join('·') : '设置';
}

interface Props { open: boolean; form: FormItem | null; onClose: () => void; }

export default function FormDesignerDrawer({ open, form, onClose }: Props) {
  const { message } = App.useApp();
  const [fields, setFields] = useState<DField[]>([]);
  const [avail, setAvail] = useState<{ field_key: string; label: string; db_type: string }[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const isManaged = form?.storage_mode === 'managed';

  useEffect(() => {
    if (open && form) {
      setLoading(true); setFields([]);
      Promise.all([fetchFormDesign(form.id), isManaged ? fetchAvailableColumns(form.id) : Promise.resolve([])])
        .then(([fs, av]) => { setFields(fs); setAvail(av); setLoading(false); });
    }
  }, [open, form, isManaged]);

  const patch = (key: string, p: Partial<DField>) => setFields((prev) => prev.map((f) => (f.field_key === key ? { ...f, ...p } : f)));
  const setRule = (key: string, rp: Partial<Rule>) => setFields((prev) => prev.map((f) => (f.field_key === key ? { ...f, _rule: { ...f._rule, ...rp } } : f)));
  const remove = (key: string) => setFields((prev) => prev.filter((f) => f.field_key !== key));

  const usedKeys = useMemo(() => new Set(fields.map((f) => f.field_key)), [fields]);
  const availOptions = avail.filter((c) => !usedKeys.has(c.field_key)).map((c) => ({ value: c.field_key, label: `${c.label}（${c.field_key}）` }));

  const addFromColumn = (key: string) => {
    const c = avail.find((x) => x.field_key === key); if (!c) return;
    setFields((prev) => [...prev, { field_key: c.field_key, label: c.label, db_type: c.db_type, is_pk: 0, is_required: 0, is_readonly: 0, is_visible: 1 }]);
  };
  const addCustom = () => {
    const key = `col_${++fSeq}`;
    setFields((prev) => [...prev, { field_key: key, label: '', db_type: 'text', is_pk: 0, is_required: 0, is_readonly: 0, is_visible: 1, _custom: true }]);
  };

  const publish = async () => {
    if (!form) return;
    if (!fields.length) { message.warning('至少保留一个字段'); return; }
    if (fields.some((f) => !f.label.trim())) { message.warning('每个字段都要填显示名'); return; }
    setSaving(true);
    try {
      const payloadFields: DesignFieldInput[] = fields.map((f) => ({
        field_key: f.field_key,
        label: f.label,
        field_type: FIELD_TYPE[ruleKind(f.db_type)] ?? 'string',
        is_required: !!f.is_required,
        is_readonly: !!f.is_readonly,
        is_visible: !!f.is_visible,
        enum_values: f._rule?.enumValues ? f._rule.enumValues.split(',').map((s) => s.trim()).filter(Boolean) : undefined,
      }));
      const validations: DesignValidationInput[] = [];
      fields.forEach((f) => {
        const r = f._rule; if (!r) return;
        const kind = ruleKind(f.db_type);
        if (kind === 'enum' && r.enumValues) {
          const values = r.enumValues.split(',').map((s) => s.trim()).filter(Boolean);
          if (values.length) validations.push({ field_key: f.field_key, rule_type: 'enum', config: { values } });
        } else if (kind === 'number' && (r.min != null || r.max != null)) {
          validations.push({ field_key: f.field_key, rule_type: 'range', config: { min: r.min ?? null, max: r.max ?? null } });
        } else if (kind === 'text') {
          if (r.pattern) validations.push({ field_key: f.field_key, rule_type: 'format', config: { pattern: r.pattern } });
          else if (r.maxLen != null) validations.push({ field_key: f.field_key, rule_type: 'format', config: { pattern: `^[\\s\\S]{0,${r.maxLen}}$` } });
        }
      });
      const { version_no } = await saveFormDesign(form.id, { fields: payloadFields, validations });
      message.success(`已发布 v${version_no}(${fields.length} 字段)`);
      onClose();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const RuleEditor = ({ f }: { f: DField }) => {
    const kind = ruleKind(isManaged ? f.db_type : f.db_type);
    const r = f._rule ?? {};
    return (
      <Space orientation="vertical" size={8} style={{ width: 240 }}>
        {kind === 'enum' && <div><div style={{ marginBottom: 4, fontSize: 12 }}>枚举值(逗号分隔)</div><Input size="small" value={r.enumValues} onChange={(e) => setRule(f.field_key, { enumValues: e.target.value })} placeholder="如:是,否,待定" /></div>}
        {kind === 'number' && <Space><InputNumber size="small" placeholder="最小" value={r.min ?? undefined} onChange={(v) => setRule(f.field_key, { min: v })} style={{ width: 110 }} /><InputNumber size="small" placeholder="最大" value={r.max ?? undefined} onChange={(v) => setRule(f.field_key, { max: v })} style={{ width: 110 }} /></Space>}
        {kind === 'text' && <><InputNumber size="small" placeholder="最大长度" value={r.maxLen ?? undefined} onChange={(v) => setRule(f.field_key, { maxLen: v })} style={{ width: '100%' }} /><Input size="small" placeholder="正则(可选)" value={r.pattern} onChange={(e) => setRule(f.field_key, { pattern: e.target.value })} /></>}
        {kind === 'date' && <Typography.Text type="secondary" style={{ fontSize: 12 }}>日期类暂用「必填」即可</Typography.Text>}
      </Space>
    );
  };

  const columns: ColumnsType<DField> = [
    { title: '数据列', dataIndex: 'field_key', width: 150, render: (v, r) => <Space size={4}><Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text>{r.is_pk ? <Tag color="gold">主键</Tag> : null}{r._custom ? <Tag color="cyan">新</Tag> : null}</Space> },
    { title: '显示名', dataIndex: 'label', width: 150, render: (v, r) => <Input size="small" value={v} placeholder="给填报人看" onChange={(e) => patch(r.field_key, { label: e.target.value })} /> },
    {
      title: '类型', dataIndex: 'db_type', width: 110,
      render: (v, r) => isManaged
        ? <Typography.Text type="secondary" style={{ fontSize: 12 }}>{v}</Typography.Text>
        : <Select size="small" style={{ width: '100%' }} value={v} options={TYPE_OPTS} onChange={(t) => patch(r.field_key, { db_type: t })} />,
    },
    { title: '必填', dataIndex: 'is_required', width: 60, render: (v, r) => <Switch size="small" checked={!!v} onChange={(c) => patch(r.field_key, { is_required: c ? 1 : 0 })} /> },
    { title: '只读', dataIndex: 'is_readonly', width: 60, render: (v, r) => <Switch size="small" checked={!!v} onChange={(c) => patch(r.field_key, { is_readonly: c ? 1 : 0 })} /> },
    { title: '可见', dataIndex: 'is_visible', width: 60, render: (v, r) => <Switch size="small" checked={!!v} onChange={(c) => patch(r.field_key, { is_visible: c ? 1 : 0 })} /> },
    { title: '校验', key: 'rule', width: 84, render: (_v, r) => <Popover trigger="click" placement="left" title={`${r.label || r.field_key} 校验`} content={<RuleEditor f={r} />}><Button size="small" type="link" style={{ padding: 0 }}>{ruleSummary(r)}</Button></Popover> },
    { title: '', key: 'del', width: 40, render: (_v, r) => <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => remove(r.field_key)} /> },
  ];

  return (
    <Drawer
      title={`表单设计 · ${form?.form_name ?? ''}`}
      open={open} onClose={onClose} size="large"
      extra={<Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={publish}>保存并发布</Button>}
    >
      {loading ? <Skeleton active /> : (
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Alert type="info" showIcon title={`数据落点:${STORAGE[form?.storage_mode ?? 'managed']} · ${form?.table_alias ?? ''}`} description="字段对应数据列(显示名给填报人看);可增删字段、配校验规则,显式发布版本。" />
          <Space>
            {isManaged
              ? <Select style={{ width: 280 }} placeholder="从表的数据列添加字段" value={null} options={availOptions} onChange={addFromColumn} disabled={!availOptions.length} />
              : <Button icon={<PlusOutlined />} onClick={addCustom}>加自定义字段</Button>}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>共 {fields.length} 个字段</Typography.Text>
          </Space>
          <Table rowKey="field_key" dataSource={fields} columns={columns} pagination={false} size="small" scroll={{ x: 'max-content' }} />
        </Space>
      )}
    </Drawer>
  );
}
