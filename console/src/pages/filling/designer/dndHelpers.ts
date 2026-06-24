// dnd-kit 事件处理纯逻辑(StrictMode 安全:key 只在事件回调里铸造,绝不用 render 期计数器/Date.now)。
import { arrayMove } from '@dnd-kit/sortable';
import type { Active, Over } from '@dnd-kit/core';
import { widgetMeta, type FieldSchema, type WidgetType, type WidgetMeta } from './formSchema';

// 在现有字段里铸造唯一 key:${widget}_${n},与已用 key 去重。
export function newFieldKey(widget: WidgetType, existing: FieldSchema[]): string {
  const used = new Set(existing.map((f) => f.key));
  let i = 1;
  let k = `${widget}_${i}`;
  while (used.has(k)) k = `${widget}_${++i}`;
  return k;
}

// 从 palette 元数据建一个全新自定义字段(custom=true,key 自动铸造)。
export function fieldFromWidget(meta: WidgetMeta, existing: FieldSchema[]): FieldSchema {
  return {
    key: newFieldKey(meta.widget, existing),
    label: meta.label,
    widget: meta.widget,
    required: false,
    readonly: false,
    visible: true,
    custom: true,
    props: { ...(meta.defaultProps ?? {}) },
    colSpan: 24,
  };
}

// 拖拽结束:palette→插入 或 画布内重排。纯函数,无变化时返回原引用。
export function applyDragEnd(prev: FieldSchema[], active: Active, over: Over | null): FieldSchema[] {
  if (!over) return prev;
  const from = active.data?.current?.from;
  if (from === 'palette') {
    const widget = active.data!.current!.widget as WidgetType;
    const f = fieldFromWidget(widgetMeta(widget), prev);
    if (over.id === 'canvas-root') return [...prev, f];
    const idx = prev.findIndex((x) => x.key === over.id);
    const next = prev.slice();
    next.splice(idx < 0 ? prev.length : idx, 0, f);
    return next;
  }
  // 画布内重排
  if (active.id !== over.id && over.id !== 'canvas-root') {
    const oldI = prev.findIndex((x) => x.key === active.id);
    const newI = prev.findIndex((x) => x.key === over.id);
    if (oldI < 0 || newI < 0) return prev;
    return arrayMove(prev, oldI, newI);
  }
  return prev;
}
