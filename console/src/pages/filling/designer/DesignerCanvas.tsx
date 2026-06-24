// 设计表单页三栏:字段面板 | 画布(可排序+空画布可落) | 属性面板。DndContext 在父级 FormDesignerPage。
import { useDroppable } from '@dnd-kit/core';
import { SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { Empty } from 'antd';
import type { FieldSchema } from './formSchema';
import FieldPalette from './FieldPalette';
import CanvasFieldRow from './CanvasFieldRow';
import PropertyPanel from './PropertyPanel';

interface Props {
  fields: FieldSchema[];
  selectedKey: string | null;
  isManaged: boolean;
  availableColumns: { field_key: string; label: string; db_type: string }[];
  onSelect: (key: string | null) => void;
  onPatch: (key: string, partial: Partial<FieldSchema>) => void;
  onRemove: (key: string) => void;
  onAddColumn: (col: { field_key: string; label: string; db_type: string }) => void;
  onAddAllColumns: () => void;
}

export default function DesignerCanvas({ fields, selectedKey, isManaged, availableColumns, onSelect, onPatch, onRemove, onAddColumn, onAddAllColumns }: Props) {
  const { setNodeRef, isOver } = useDroppable({ id: 'canvas-root' });
  const usedKeys = new Set(fields.map((f) => f.key));
  const selected = fields.find((f) => f.key === selectedKey) ?? null;

  return (
    <div style={{ display: 'flex', flex: 1, minHeight: 0, height: '100%' }}>
      <FieldPalette isManaged={isManaged} availableColumns={availableColumns} usedKeys={usedKeys} onAddColumn={onAddColumn} onAddAllColumns={onAddAllColumns} />

      <div
        ref={setNodeRef}
        onClick={() => onSelect(null)}
        style={{ flex: 1, overflowY: 'auto', padding: 24, background: isOver ? '#eef4fb' : '#f4f7fb', transition: 'background .15s' }}
      >
        <div style={{ maxWidth: 640, margin: '0 auto' }}>
          <SortableContext items={fields.map((f) => f.key)} strategy={verticalListSortingStrategy}>
            {fields.map((f) => (
              <CanvasFieldRow
                key={f.key}
                field={f}
                selected={selectedKey === f.key}
                onSelect={() => onSelect(f.key)}
                onRemove={() => onRemove(f.key)}
              />
            ))}
          </SortableContext>
          {fields.length === 0 && <Empty description="从左侧拖入字段,或从数据列添加" style={{ marginTop: 80 }} />}
        </div>
      </div>

      <PropertyPanel field={selected} onPatch={onPatch} />
    </div>
  );
}
