// 右侧属性面板:编辑当前选中字段。v1 字段标识(key)锁定(物理列=列名;自定义=自动铸造),只改显示名等。
import { useEffect, useState } from 'react';
import { App, Typography, Input, Select, Switch, Segmented, Space, InputNumber, Button, Empty, Tag, Tooltip } from 'antd';
import { PlusOutlined, DeleteOutlined, BulbOutlined } from '@ant-design/icons';
import { WIDGETS, widgetMeta, type FieldSchema, type WidgetType, type FieldProps } from './formSchema';
import { fetchAiConfig, fillingSuggestField } from '../../../api';
import { useProject } from '../../../context/ProjectContext';

interface Props {
  field: FieldSchema | null;
  onPatch: (key: string, partial: Partial<FieldSchema>) => void;
}

const Label = ({ children }: { children: React.ReactNode }) => (
  <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 4, marginTop: 14 }}>{children}</Typography.Text>
);

export default function PropertyPanel({ field, onPatch }: Props) {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  // AI 字段建议是否可用(总开关 + field_suggest 功能开关);拉一次。
  const [aiSuggest, setAiSuggest] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  useEffect(() => {
    fetchAiConfig()
      .then((c) => setAiSuggest(!!c.ai_enabled && c.feature_flags?.field_suggest !== false))
      .catch(() => setAiSuggest(false));
  }, []);

  const wrap = (inner: React.ReactNode) => (
    <div style={{ width: 320, flex: '0 0 320px', borderLeft: '1px solid #edf2f8', padding: 16, overflowY: 'auto', background: '#fafbfd' }}>{inner}</div>
  );

  if (!field) {
    return wrap(<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="从中间画布选择一个字段进行配置" style={{ marginTop: 60 }} />);
  }

  const meta = widgetMeta(field.widget);
  const p = field.props ?? {};
  const isDbCol = !field.custom;
  const isNumber = field.widget === 'number' || field.widget === 'integer' || field.widget === 'amount';
  const isText = field.widget === 'input' || field.widget === 'textarea' || field.widget === 'email' || field.widget === 'phone';

  const setProps = (patch: Partial<FieldProps>) => onPatch(field.key, { props: { ...p, ...patch } });
  const changeWidget = (w: WidgetType) => {
    // 切 widget → 重置不兼容 props,仅保留 placeholder
    onPatch(field.key, { widget: w, props: { placeholder: p.placeholder, ...(widgetMeta(w).defaultProps ?? {}) } });
  };
  const setOption = (idx: number, patch: Partial<{ label: string; value: string }>) => {
    const options = [...(p.options ?? [])];
    options[idx] = { ...options[idx], ...patch };
    setProps({ options });
  };

  // AI 字段建议:按字段标识规则推断中文名(+ 枚举候选,若控件支持选项)。
  const runSuggest = async () => {
    setSuggesting(true);
    try {
      const res = await fillingSuggestField(field.key, currentProjectId);
      if (!res.enabled) { message.info('AI 已关闭,可在「智能配置 › AI 配置」开启'); return; }
      if (!res.label && !(res.enum && res.enum.length)) { message.info(`未匹配到「${field.key}」的建议`); return; }
      const patch: Partial<FieldSchema> = {};
      if (res.label) patch.label = res.label;
      if (res.enum && res.enum.length && meta.hasOptions) {
        patch.props = { ...p, options: res.enum.map((v) => ({ label: v, value: v })) };
      }
      onPatch(field.key, patch);
      const fromMemory = res.source === 'project_memory';
      const parts = [res.label && `中文名「${res.label}」`, res.enum && meta.hasOptions && `${res.enum.length} 个枚举`].filter(Boolean);
      message.success(`已应用${fromMemory ? '项目专属' : ''}建议:${parts.join(' · ')}`);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || e?.message || '建议失败');
    } finally {
      setSuggesting(false);
    }
  };

  return wrap(
    <>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <Typography.Text strong>字段属性</Typography.Text>
        {isDbCol ? <Tag color="blue">物理列{field.dbType ? ` · ${field.dbType}` : ''}</Tag> : <Tag color="cyan">自定义</Tag>}
      </Space>

      <Label>显示名</Label>
      <Space.Compact style={{ width: '100%' }}>
        <Input value={field.label} placeholder="给填报人看的名称" onChange={(e) => onPatch(field.key, { label: e.target.value })} />
        {aiSuggest && (
          <Tooltip title="按字段标识规则推断中文名(及枚举候选)">
            <Button icon={<BulbOutlined />} loading={suggesting} onClick={runSuggest} />
          </Tooltip>
        )}
      </Space.Compact>

      <Label>字段标识</Label>
      <Input value={field.key} disabled variant="filled" />

      <Label>控件类型</Label>
      <Select
        style={{ width: '100%' }}
        value={field.widget}
        popupMatchSelectWidth={false}
        options={WIDGETS.map((w) => ({ value: w.widget, label: w.label }))}
        onChange={changeWidget}
      />

      <Label>布局宽度</Label>
      <Segmented
        block
        value={field.colSpan ?? 24}
        options={[{ label: '整行', value: 24 }, { label: '半行', value: 12 }, { label: '三分之一', value: 8 }]}
        onChange={(v) => onPatch(field.key, { colSpan: v as number })}
      />

      <div style={{ display: 'flex', gap: 16, marginTop: 14 }}>
        <Space size={6}><Switch size="small" checked={field.required} onChange={(c) => onPatch(field.key, { required: c })} /><span style={{ fontSize: 13 }}>必填</span></Space>
        <Space size={6}><Switch size="small" checked={field.readonly} onChange={(c) => onPatch(field.key, { readonly: c })} /><span style={{ fontSize: 13 }}>只读</span></Space>
        <Space size={6}><Switch size="small" checked={field.visible} onChange={(c) => onPatch(field.key, { visible: c })} /><span style={{ fontSize: 13 }}>可见</span></Space>
      </div>

      <Label>占位提示</Label>
      <Input value={p.placeholder ?? ''} placeholder="输入框灰字提示" onChange={(e) => setProps({ placeholder: e.target.value })} />

      {meta.hasOptions && (
        <>
          <Label>选项</Label>
          <Space orientation="vertical" size={6} style={{ width: '100%' }}>
            {(p.options ?? []).map((o, idx) => (
              <Space.Compact key={idx} style={{ width: '100%' }}>
                <Input style={{ width: '50%' }} placeholder="显示" value={o.label} onChange={(e) => setOption(idx, { label: e.target.value })} />
                <Input style={{ width: '50%' }} placeholder="值" value={o.value} onChange={(e) => setOption(idx, { value: e.target.value })} />
                <Button danger icon={<DeleteOutlined />} onClick={() => setProps({ options: (p.options ?? []).filter((_, i) => i !== idx) })} />
              </Space.Compact>
            ))}
            <Button block icon={<PlusOutlined />} onClick={() => setProps({ options: [...(p.options ?? []), { label: '', value: '' }] })}>加选项</Button>
          </Space>
        </>
      )}

      {isNumber && (
        <>
          <Label>数值范围 / 精度</Label>
          <Space.Compact style={{ width: '100%' }}>
            <InputNumber style={{ width: '40%' }} placeholder="最小" value={p.min ?? undefined} onChange={(v) => setProps({ min: v })} />
            <InputNumber style={{ width: '40%' }} placeholder="最大" value={p.max ?? undefined} onChange={(v) => setProps({ max: v })} />
            <InputNumber style={{ width: '20%' }} placeholder="位" min={0} max={6} value={p.precision ?? undefined} onChange={(v) => setProps({ precision: v ?? undefined })} />
          </Space.Compact>
        </>
      )}

      {isText && (
        <>
          <Label>最大长度 / 正则</Label>
          <Space orientation="vertical" size={6} style={{ width: '100%' }}>
            <InputNumber style={{ width: '100%' }} placeholder="最大长度" min={0} value={p.maxLen ?? undefined} onChange={(v) => setProps({ maxLen: v })} />
            <Input placeholder="正则(可选)" value={p.pattern ?? ''} onChange={(e) => setProps({ pattern: e.target.value })} />
          </Space>
        </>
      )}
    </>,
  );
}
