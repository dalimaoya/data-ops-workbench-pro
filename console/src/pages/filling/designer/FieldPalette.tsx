// 左侧字段面板:WIDGETS 按 基础/高级 分组,每项是拖拽源;managed 表单另给「从数据列添加」。
import { useDraggable } from '@dnd-kit/core';
import { Typography, Space, Select, Divider, Button } from 'antd';
import {
  FontSizeOutlined, AlignLeftOutlined, FieldNumberOutlined, NumberOutlined, PayCircleOutlined,
  DownSquareOutlined, CheckCircleOutlined, CheckSquareOutlined, CalendarOutlined, ClockCircleOutlined,
  SwapOutlined, MailOutlined, MobileOutlined, AppstoreOutlined,
} from '@ant-design/icons';
import type { ComponentType } from 'react';
import { WIDGETS, type WidgetMeta } from './formSchema';

// 按名单独导入(勿用 import * — Vite dev 会拉全部上千图标拖垮首屏)。
const ICONS: Record<string, ComponentType<{ style?: React.CSSProperties }>> = {
  FontSizeOutlined, AlignLeftOutlined, FieldNumberOutlined, NumberOutlined, PayCircleOutlined,
  DownSquareOutlined, CheckCircleOutlined, CheckSquareOutlined, CalendarOutlined, ClockCircleOutlined,
  SwapOutlined, MailOutlined, MobileOutlined,
};
const iconOf = (name: string) => ICONS[name] ?? AppstoreOutlined;

function PaletteItem({ meta }: { meta: WidgetMeta }) {
  const { setNodeRef, listeners, attributes, isDragging } = useDraggable({
    id: `palette:${meta.widget}`,
    data: { from: 'palette', widget: meta.widget },
  });
  const Ico = iconOf(meta.icon);
  return (
    <div
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      style={{
        display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px',
        border: '1px solid #edf2f8', borderRadius: 8, background: '#fff',
        cursor: 'grab', opacity: isDragging ? 0.4 : 1, fontSize: 13, userSelect: 'none',
      }}
    >
      <Ico style={{ color: '#1f64e8' }} />
      <span>{meta.label}</span>
    </div>
  );
}

interface Props {
  isManaged: boolean;
  availableColumns: { field_key: string; label: string; db_type: string }[];
  usedKeys: Set<string>;
  onAddColumn: (col: { field_key: string; label: string; db_type: string }) => void;
  onAddAllColumns: () => void;
}

export default function FieldPalette({ isManaged, availableColumns, usedKeys, onAddColumn, onAddAllColumns }: Props) {
  const basic = WIDGETS.filter((w) => w.category === 'basic');
  const adv = WIDGETS.filter((w) => w.category === 'advanced');
  const avail = availableColumns.filter((c) => !usedKeys.has(c.field_key));

  return (
    <div style={{ width: 220, flex: '0 0 220px', overflowY: 'auto', padding: 12, borderRight: '1px solid #edf2f8', background: '#fafbfd' }}>
      {isManaged && (
        <>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>从数据列添加</Typography.Text>
          <Select
            style={{ width: '100%', marginTop: 6 }}
            size="small"
            placeholder={avail.length ? '选择物理列' : '列已全部加入'}
            value={null}
            disabled={!avail.length}
            popupMatchSelectWidth={false}
            options={avail.map((c) => ({ value: c.field_key, label: `${c.label}(${c.field_key})` }))}
            onChange={(v) => { const c = avail.find((x) => x.field_key === v); if (c) onAddColumn(c); }}
          />
          <Button block size="small" style={{ marginTop: 6 }} disabled={!avail.length} onClick={onAddAllColumns}>
            一键导入全部列{avail.length ? `(${avail.length})` : ''}
          </Button>
          <Divider style={{ margin: '12px 0 8px' }} />
        </>
      )}
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>基础字段</Typography.Text>
      <Space orientation="vertical" size={6} style={{ width: '100%', marginTop: 6 }}>
        {basic.map((m) => <PaletteItem key={m.widget} meta={m} />)}
      </Space>
      <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 14 }}>高级字段</Typography.Text>
      <Space orientation="vertical" size={6} style={{ width: '100%', marginTop: 6 }}>
        {adv.map((m) => <PaletteItem key={m.widget} meta={m} />)}
      </Space>
    </div>
  );
}
