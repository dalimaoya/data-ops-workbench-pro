// 表单设计器 canonical 模型 + 适配层(task #2)。
//
// 设计取舍:x-render 实测与本项目 antd6+React19 结构性不兼容(form-render 踩 antd5 时代
// rc-picker 内部路径、fr-generator 踩 React19 已删的 findDOMNode),故自研 antd6 设计器,
// 仅沿用 x-render 的 JSON-schema "形状" 作为存储约定。
//
// 持久化:零后端改动。后端 form_field_def 只认 field_key/field_type/db_mapping_field/is_*/
// enum_values + 校验规则;widget/props/布局 这些纯前端信息塞进设计版本已有的 design_json
// blob(后端 FormDesignVersion.design_json,saveFormDesign 已在 POST design、active 已回传 design),
// 完全向后兼容:老版本 design 为空 → widget 由 field_type 反推。

import type { DesignFieldInput, DesignValidationInput } from '../../../api/types';

// ── widget 体系 ──────────────────────────────────────────────────────────
export type WidgetType =
  | 'input' | 'textarea' | 'number' | 'integer' | 'amount'
  | 'select' | 'radio' | 'checkbox' | 'multiSelect'
  | 'date' | 'datetime' | 'switch'
  | 'email' | 'phone';

// 后端 field_type 受限集:string | number | date | datetime | enum | bool
export type FieldType = 'string' | 'number' | 'date' | 'datetime' | 'enum' | 'bool';

export interface WidgetOption { label: string; value: string }

export interface FieldProps {
  placeholder?: string;
  min?: number | null;
  max?: number | null;
  maxLen?: number | null;
  pattern?: string;        // 自定义正则(format 校验)
  options?: WidgetOption[]; // select/radio/checkbox 选项
  money?: boolean;         // amount:按金额展示
  precision?: number;      // number/amount 小数位
}

// 设计器内的 canonical 字段。key 即 field_key 即 db_mapping_field(console 约定物理列名)。
export interface FieldSchema {
  key: string;
  label: string;
  widget: WidgetType;
  required: boolean;
  readonly: boolean;
  visible: boolean;
  isPk?: boolean;          // 主键(来自库表元数据,只读展示)
  dbType?: string;         // 物理 db_data_type(managed 列展示用)
  custom?: boolean;        // 非来自库表的自定义字段
  props?: FieldProps;
  colSpan?: number;        // 竖排表单布局:24 栅格跨度(默认 24=整行)
}

export interface FormSchema {
  fields: FieldSchema[];
  version: number;
}

// design_json blob 里我们这层写入的形状(只占 widgets 子键,不与后端其它 layout meta 冲突)。
interface DesignBlob {
  schemaVersion?: number;
  widgets?: Record<string, { widget?: WidgetType; props?: FieldProps; colSpan?: number }>;
}

// ── widget 元数据(设计器左侧字段面板由此渲染)─────────────────────────────
export interface WidgetMeta {
  widget: WidgetType;
  label: string;
  icon: string;            // @ant-design/icons 名(由面板按名取组件)
  category: 'basic' | 'advanced';
  fieldType: FieldType;
  hasOptions?: boolean;    // 需要配选项(select/radio/checkbox)
  multi?: boolean;         // 多值(checkbox/multiSelect)→ 不走 enum 严格校验
  defaultProps?: FieldProps;
}

export const WIDGETS: WidgetMeta[] = [
  { widget: 'input', label: '单行文本', icon: 'FontSizeOutlined', category: 'basic', fieldType: 'string' },
  { widget: 'textarea', label: '多行文本', icon: 'AlignLeftOutlined', category: 'basic', fieldType: 'string' },
  { widget: 'number', label: '数字', icon: 'FieldNumberOutlined', category: 'basic', fieldType: 'number' },
  { widget: 'integer', label: '整数', icon: 'NumberOutlined', category: 'basic', fieldType: 'number', defaultProps: { precision: 0 } },
  { widget: 'amount', label: '金额', icon: 'PayCircleOutlined', category: 'basic', fieldType: 'number', defaultProps: { money: true, precision: 2 } },
  { widget: 'select', label: '下拉选择', icon: 'DownSquareOutlined', category: 'basic', fieldType: 'enum', hasOptions: true },
  { widget: 'radio', label: '单选框组', icon: 'CheckCircleOutlined', category: 'basic', fieldType: 'enum', hasOptions: true },
  { widget: 'checkbox', label: '多选框组', icon: 'CheckSquareOutlined', category: 'basic', fieldType: 'string', hasOptions: true, multi: true },
  { widget: 'date', label: '日期', icon: 'CalendarOutlined', category: 'basic', fieldType: 'date' },
  { widget: 'datetime', label: '时间', icon: 'ClockCircleOutlined', category: 'basic', fieldType: 'datetime' },
  { widget: 'switch', label: '开关', icon: 'SwapOutlined', category: 'basic', fieldType: 'bool' },
  { widget: 'email', label: '邮箱', icon: 'MailOutlined', category: 'advanced', fieldType: 'string', defaultProps: { pattern: '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$' } },
  { widget: 'phone', label: '手机', icon: 'MobileOutlined', category: 'advanced', fieldType: 'string', defaultProps: { pattern: '^1[3-9]\\d{9}$' } },
];

const WIDGET_BY_KEY: Record<string, WidgetMeta> = Object.fromEntries(WIDGETS.map((w) => [w.widget, w]));
export const widgetMeta = (w: WidgetType): WidgetMeta => WIDGET_BY_KEY[w] ?? WIDGET_BY_KEY.input;
export const widgetToFieldType = (w: WidgetType): FieldType => widgetMeta(w).fieldType;

// 从物理列类型/枚举反推 widget(老版本无 design blob、或库表自动生成时用)。
export function inferWidget(fieldType?: string, dbType?: string, hasEnum?: boolean): WidgetType {
  if (hasEnum) return 'select';
  const t = (fieldType || dbType || '').toLowerCase();
  if (/bool|bit/.test(t)) return 'switch';
  if (/datetime|timestamp/.test(t)) return 'datetime';
  if (/date/.test(t)) return 'date';
  if (/int|serial|number|decimal|numeric|float|double|amount|money/.test(t)) {
    return /amount|money|decimal|numeric/.test(t) ? 'amount' : 'number';
  }
  return 'input';
}

// ── 适配:后端 active 响应 → FormSchema ────────────────────────────────────
// active.fields: { field_key,label,field_type,db_mapping_field,enum_values,is_required,is_readonly,is_visible,display_order }
// active.design: DesignBlob(widget/props/colSpan,按 field_key 索引)
// fieldMap: 物理列元数据(db_data_type / is_primary_key),按 field_name 索引
export function activeToSchema(active: any, fieldMap: Record<string, any> = {}): FormSchema {
  const blob: DesignBlob = (active?.design && typeof active.design === 'object') ? active.design : {};
  const widgets = blob.widgets ?? {};
  const fields: any[] = active?.fields ?? [];
  return {
    version: blob.schemaVersion ?? 1,
    fields: fields.map((d) => {
      const col = fieldMap[d.db_mapping_field] ?? {};
      const enumVals: string[] = Array.isArray(d.enum_values) ? d.enum_values.map(String) : [];
      const saved = widgets[d.field_key] ?? {};
      const widget = saved.widget ?? inferWidget(d.field_type, col.db_data_type, enumVals.length > 0);
      const props: FieldProps = { ...(saved.props ?? {}) };
      if (enumVals.length && !props.options) props.options = enumVals.map((v) => ({ label: v, value: v }));
      return {
        key: d.field_key,
        label: d.label ?? d.field_key,
        widget,
        required: !!d.is_required,
        readonly: !!d.is_readonly,
        visible: d.is_visible === false ? false : true,
        isPk: !!col.is_primary_key,
        dbType: col.db_data_type ?? d.field_type,
        props,
        colSpan: saved.colSpan ?? 24,
      } as FieldSchema;
    }),
  };
}

// ── 适配:FormSchema → 保存载荷(fields + validations + design)────────────
export interface SaveDesignPayload {
  fields: DesignFieldInput[];
  validations: DesignValidationInput[];
  design: DesignBlob;
}

export function schemaToSavePayload(schema: FormSchema): SaveDesignPayload {
  const fields: DesignFieldInput[] = [];
  const validations: DesignValidationInput[] = [];
  const widgets: DesignBlob['widgets'] = {};

  schema.fields.forEach((f) => {
    const meta = widgetMeta(f.widget);
    const optionVals = (f.props?.options ?? []).map((o) => o.value).filter(Boolean);
    fields.push({
      field_key: f.key,
      label: f.label || f.key,
      field_type: meta.fieldType,
      is_required: f.required,
      is_readonly: f.readonly,
      is_visible: f.visible,
      enum_values: meta.fieldType === 'enum' && optionVals.length ? optionVals : undefined,
    });

    const p = f.props ?? {};
    // 单选枚举 → enum 校验;多选不走严格 enum
    if (meta.fieldType === 'enum' && optionVals.length && !meta.multi) {
      validations.push({ field_key: f.key, rule_type: 'enum', config: { values: optionVals } });
    }
    if (meta.fieldType === 'number' && (p.min != null || p.max != null)) {
      validations.push({ field_key: f.key, rule_type: 'range', config: { min: p.min ?? null, max: p.max ?? null } });
    }
    if (p.pattern) {
      validations.push({ field_key: f.key, rule_type: 'format', config: { pattern: p.pattern } });
    } else if (p.maxLen != null) {
      validations.push({ field_key: f.key, rule_type: 'format', config: { pattern: `^[\\s\\S]{0,${p.maxLen}}$` } });
    }

    widgets[f.key] = { widget: f.widget, props: f.props, colSpan: f.colSpan };
  });

  return { fields, validations, design: { schemaVersion: schema.version || 1, widgets } };
}

// schema 模式表单(尚无设计器版本):从 form_schema.fields(build_form_schema_from_table 形状)
// 预填 FieldSchema[],让设计器打开现有表单时是「编辑」而非空白。
export function fieldsFromFormSchema(formSchema: any): FieldSchema[] {
  const fields: any[] = formSchema?.fields ?? [];
  return fields.map((f) => {
    const enumOpts: any[] = Array.isArray(f.enum_options) ? f.enum_options : [];
    const widget = inferWidget(undefined, f.db_data_type, enumOpts.length > 0);
    const props: FieldProps = { ...(widgetMeta(widget).defaultProps ?? {}) };
    if (enumOpts.length) props.options = enumOpts.map((v) => ({ label: String(v), value: String(v) }));
    return {
      key: f.field_name,
      label: f.field_alias || f.field_name,
      widget,
      required: !!f.required,
      readonly: f.editable === false,
      visible: true,
      isPk: !!f.primary_key,
      dbType: f.db_data_type,
      props,
      colSpan: 24,
    } as FieldSchema;
  });
}

// 从库表物理列建一个字段(task #4 自动生成的基本单元)。
export function fieldFromColumn(col: { field_key: string; label: string; db_type: string }): FieldSchema {
  const widget = inferWidget(undefined, col.db_type, false);
  return {
    key: col.field_key,
    label: col.label || col.field_key,
    widget,
    required: false,
    readonly: false,
    visible: true,
    dbType: col.db_type,
    props: { ...(widgetMeta(widget).defaultProps ?? {}) },
    colSpan: 24,
  };
}
