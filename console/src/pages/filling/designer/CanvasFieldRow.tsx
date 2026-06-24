// 画布内一行 = 可排序卡片。预览控件 disabled(避免 antd 控件抢指针);
// 拖拽只在专用手柄(setActivatorNodeRef)上,卡片体可点击选中。
import { useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Typography, Tag, Button } from 'antd';
import { HolderOutlined, DeleteOutlined } from '@ant-design/icons';
import { widgetMeta, type FieldSchema } from './formSchema';
import { renderWidgetPreview } from './widgetPreview';

interface Props {
  field: FieldSchema;
  selected: boolean;
  onSelect: () => void;
  onRemove: () => void;
}

export default function CanvasFieldRow({ field, selected, onSelect, onRemove }: Props) {
  const { setNodeRef, setActivatorNodeRef, attributes, listeners, transform, transition, isDragging } = useSortable({ id: field.key });
  return (
    <div
      ref={setNodeRef}
      onClick={(e) => { e.stopPropagation(); onSelect(); }}
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.4 : 1,
        border: `1px solid ${selected ? '#1f64e8' : '#edf2f8'}`,
        boxShadow: selected ? '0 0 0 3px rgba(47,124,255,.1)' : '0 1px 2px rgba(18,47,92,.04)',
        borderRadius: 10, background: '#fff', padding: '10px 12px', marginBottom: 8, cursor: 'pointer',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
        <span
          ref={setActivatorNodeRef}
          {...attributes}
          {...listeners}
          onClick={(e) => e.stopPropagation()}
          style={{ cursor: 'grab', color: '#b6c2d4', display: 'inline-flex' }}
        >
          <HolderOutlined />
        </span>
        <span style={{ fontWeight: 500, color: '#102033' }}>{field.label || field.key}</span>
        {field.required && <span style={{ color: '#ff4d4f' }}>*</span>}
        {field.isPk ? <Tag color="gold" style={{ transform: 'scale(.82)', marginInlineEnd: 0 }}>主键</Tag> : null}
        {!field.visible && <Tag style={{ marginInlineEnd: 0 }}>隐藏</Tag>}
        <span style={{ flex: 1 }} />
        <Typography.Text type="secondary" style={{ fontSize: 11 }}>{widgetMeta(field.widget).label}</Typography.Text>
        <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={(e) => { e.stopPropagation(); onRemove(); }} />
      </div>
      <div style={{ pointerEvents: 'none' }}>{renderWidgetPreview(field)}</div>
    </div>
  );
}
