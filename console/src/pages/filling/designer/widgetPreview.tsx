// 按 widget 渲染一个控件预览。画布里用 disabled(只读,避免 antd 控件抢指针);
// 填报预览(单据)用 disabled=false;台账网格预览用 size=small。
import { Input, InputNumber, Select, Radio, Checkbox, Switch, DatePicker } from 'antd';
import type { FieldSchema } from './formSchema';

type Size = 'small' | 'middle' | 'large';

export function renderWidgetPreview(field: FieldSchema, opts?: { disabled?: boolean; size?: Size }) {
  const disabled = opts?.disabled ?? true;
  const size = opts?.size;
  const ph = field.props?.placeholder || `请输入${field.label}`;
  const sel = `请选择${field.label}`;
  const options = (field.props?.options ?? []).map((o) => ({ label: o.label || o.value, value: o.value }));
  const wide = { disabled, size, style: { width: '100%' } } as const;
  switch (field.widget) {
    case 'textarea':
      return <Input.TextArea disabled={disabled} placeholder={ph} rows={2} />;
    case 'number':
    case 'integer':
      return <InputNumber {...wide} placeholder={ph} precision={field.props?.precision} />;
    case 'amount':
      return <InputNumber {...wide} placeholder={ph} precision={field.props?.precision ?? 2} />;
    case 'select':
      return <Select {...wide} placeholder={sel} options={options} />;
    case 'multiSelect':
      return <Select {...wide} mode="multiple" placeholder={sel} options={options} />;
    case 'radio':
      return <Radio.Group disabled={disabled} options={options} />;
    case 'checkbox':
      return <Checkbox.Group disabled={disabled} options={options} />;
    case 'date':
      return <DatePicker {...wide} placeholder={sel} />;
    case 'datetime':
      return <DatePicker {...wide} showTime placeholder={sel} />;
    case 'switch':
      return <Switch disabled={disabled} size={size === 'small' ? 'small' : 'default'} />;
    default:
      return <Input disabled={disabled} size={size} placeholder={ph} />;
  }
}
