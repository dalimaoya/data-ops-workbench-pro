// 全屏表单设计器(AppShell 外的 RequireAuth 路由,/filling/forms/:id/design)。
// 拥有全部设计器状态 + 单个 DndContext;顶栏 设计表单/表单设置 切换 + 预览 + 保存并发布 + 关闭。
import { useEffect, useMemo, useState } from 'react';
import { useParams, useNavigate, useLocation } from 'react-router-dom';
import { App, Button, Segmented, Typography, Skeleton, Space, Descriptions, Tag, Drawer, Row, Col } from 'antd';
import { SaveOutlined, CloseOutlined, EyeOutlined } from '@ant-design/icons';
import {
  DndContext, DragOverlay, PointerSensor, KeyboardSensor, useSensor, useSensors, closestCenter,
  type DragStartEvent, type DragEndEvent, type UniqueIdentifier,
} from '@dnd-kit/core';
import { sortableKeyboardCoordinates } from '@dnd-kit/sortable';
import { fetchFormSchema, fetchAvailableColumns, saveFormDesign } from '../../../api';
import type { FormItem } from '../../../api/types';
import { schemaToSavePayload, widgetMeta, fieldFromColumn, type FieldSchema, type FormSchema, type WidgetType } from './formSchema';
import { applyDragEnd } from './dndHelpers';
import { renderWidgetPreview } from './widgetPreview';
import DesignerCanvas from './DesignerCanvas';
import LedgerPreview from './LedgerPreview';

const STORAGE: Record<string, string> = { managed: '回写业务表', collect: '平台采集表', create: '新建表' };
const SUBMIT: Record<string, string> = { review_writeback: '审核后回写', direct: '直接回写', draft_only: '仅草稿' };
const chip: React.CSSProperties = { padding: '6px 12px', background: '#1f64e8', color: '#fff', borderRadius: 8, fontSize: 13, boxShadow: '0 8px 20px rgba(31,100,232,.3)' };

export default function FormDesignerPage() {
  const { id } = useParams();
  const formId = Number(id);
  const navigate = useNavigate();
  const location = useLocation();
  const { message } = App.useApp();

  const [form] = useState<FormItem | null>((location.state as { form?: FormItem } | null)?.form ?? null);
  const [schema, setSchema] = useState<FormSchema | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<UniqueIdentifier | null>(null);
  const [availableColumns, setAvailableColumns] = useState<{ field_key: string; label: string; db_type: string }[]>([]);
  const [tab, setTab] = useState('design');
  const [saving, setSaving] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  // 默认按表单的填报模式选预览视图:台账(多行)→ Excel 网格;单据(单行)→ 竖排表单。
  const [previewMode, setPreviewMode] = useState<'form' | 'ledger'>(((location.state as { form?: FormItem } | null)?.form?.multi_row_enabled) ? 'ledger' : 'form');

  const isManaged = form?.storage_mode === 'managed';

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  useEffect(() => {
    if (!formId || !form) return;
    fetchFormSchema(formId).then(setSchema).catch(() => setSchema({ fields: [], version: 1 }));
    if (isManaged) fetchAvailableColumns(formId).then(setAvailableColumns).catch(() => undefined);
  }, [formId, form, isManaged]);

  const patchField = (key: string, partial: Partial<FieldSchema>) =>
    setSchema((prev) => (prev ? { ...prev, fields: prev.fields.map((f) => (f.key === key ? { ...f, ...partial } : f)) } : prev));
  const removeField = (key: string) => {
    setSchema((prev) => (prev ? { ...prev, fields: prev.fields.filter((f) => f.key !== key) } : prev));
    setSelectedKey((k) => (k === key ? null : k));
  };
  const addColumn = (col: { field_key: string; label: string; db_type: string }) =>
    setSchema((prev) => (prev && !prev.fields.some((f) => f.key === col.field_key) ? { ...prev, fields: [...prev.fields, fieldFromColumn(col)] } : prev));
  // 一键按表生成:把库表里尚未加入的物理列全部建成字段(规则推断 widget,无 AI)。
  const addAllColumns = () =>
    setSchema((prev) => {
      if (!prev) return prev;
      const used = new Set(prev.fields.map((f) => f.key));
      const add = availableColumns.filter((c) => !used.has(c.field_key)).map(fieldFromColumn);
      return add.length ? { ...prev, fields: [...prev.fields, ...add] } : prev;
    });

  const onDragEnd = (e: DragEndEvent) => {
    setActiveId(null);
    setSchema((prev) => (prev ? { ...prev, fields: applyDragEnd(prev.fields, e.active, e.over) } : prev));
  };

  const save = async () => {
    if (!schema) return;
    if (!schema.fields.length) { message.warning('至少添加一个字段'); return; }
    if (schema.fields.some((f) => !f.label.trim())) { message.warning('每个字段都要填显示名'); return; }
    setSaving(true);
    try {
      const { version_no } = await saveFormDesign(formId, schemaToSavePayload(schema));
      message.success(`已发布 v${version_no}(${schema.fields.length} 字段)`);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || e?.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const overlay = useMemo(() => {
    if (!activeId) return null;
    const s = String(activeId);
    if (s.startsWith('palette:')) return <div style={chip}>{widgetMeta(s.split(':')[1] as WidgetType).label}</div>;
    const f = schema?.fields.find((x) => x.key === activeId);
    return f ? <div style={chip}>{f.label || f.key}</div> : null;
  }, [activeId, schema]);

  if (!form) {
    return (
      <div style={{ height: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <Space orientation="vertical" align="center">
          <Typography.Text type="secondary">请从表单列表进入设计器</Typography.Text>
          <Button type="primary" onClick={() => navigate('/filling/forms')}>返回表单列表</Button>
        </Space>
      </div>
    );
  }

  const visibleFields = schema?.fields.filter((f) => f.visible) ?? [];

  return (
    <div style={{ height: '100vh', background: '#fff', display: 'flex', flexDirection: 'column' }}>
      {/* 顶栏 */}
      <div style={{ height: 56, flex: '0 0 56px', borderBottom: '1px solid #edf2f8', display: 'flex', alignItems: 'center', padding: '0 16px', gap: 12 }}>
        <Typography.Text strong style={{ fontSize: 15 }}>{form.form_name}</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>表单设计器</Typography.Text>
        <span style={{ flex: 1 }} />
        <Segmented value={tab} onChange={(v) => setTab(v as string)} options={[{ label: '设计表单', value: 'design' }, { label: '表单设置', value: 'settings' }]} />
        <span style={{ flex: 1 }} />
        <Button icon={<EyeOutlined />} onClick={() => setPreviewOpen(true)}>预览</Button>
        <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={save}>保存并发布</Button>
        <Button icon={<CloseOutlined />} onClick={() => navigate('/filling/forms')}>关闭</Button>
      </div>

      {/* 主体 */}
      <div style={{ flex: 1, minHeight: 0 }}>
        {!schema ? (
          <Skeleton active style={{ padding: 24 }} />
        ) : tab === 'design' ? (
          <DndContext sensors={sensors} collisionDetection={closestCenter}
            onDragStart={(e: DragStartEvent) => setActiveId(e.active.id)}
            onDragEnd={onDragEnd} onDragCancel={() => setActiveId(null)}>
            <DesignerCanvas
              fields={schema.fields} selectedKey={selectedKey} isManaged={isManaged}
              availableColumns={availableColumns} onSelect={setSelectedKey}
              onPatch={patchField} onRemove={removeField} onAddColumn={addColumn} onAddAllColumns={addAllColumns}
            />
            <DragOverlay>{overlay}</DragOverlay>
          </DndContext>
        ) : (
          <div style={{ maxWidth: 720, margin: '24px auto', padding: 16 }}>
            <Descriptions
              bordered column={1} size="small"
              items={[
                { key: 'name', label: '表单名称', children: form.form_name },
                { key: 'code', label: '表单编码', children: form.form_code },
                { key: 'store', label: '数据落点', children: `${STORAGE[form.storage_mode] ?? form.storage_mode} · ${form.table_alias}` },
                { key: 'submit', label: '提交方式', children: SUBMIT[form.submit_mode] ?? form.submit_mode },
                { key: 'mode', label: '填报模式', children: form.multi_row_enabled ? <Tag color="green">台账(多行)</Tag> : <Tag>单据(单行)</Tag> },
                { key: 'design', label: '设计模式', children: form.design_mode === 'designer' ? <Tag color="purple">设计器</Tag> : <Tag>schema</Tag> },
                { key: 'count', label: '字段数', children: schema.fields.length },
              ]}
            />
            <Typography.Paragraph type="secondary" style={{ marginTop: 12, fontSize: 12 }}>
              填报模式(单据/台账)在新建表单时确定;此处只读展示。设计器负责定义字段,保存后表单切换为「设计器」模式。
            </Typography.Paragraph>
          </div>
        )}
      </div>

      <Drawer open={previewOpen} onClose={() => setPreviewOpen(false)} title="填报预览" size="large">
        <Segmented
          value={previewMode}
          onChange={(v) => setPreviewMode(v as 'form' | 'ledger')}
          options={[{ label: '单据(单行)', value: 'form' }, { label: '台账(Excel 网格)', value: 'ledger' }]}
          style={{ marginBottom: 16 }}
        />
        {previewMode === 'ledger' ? (
          <LedgerPreview fields={schema?.fields ?? []} />
        ) : (
          <Row gutter={[16, 12]}>
            {visibleFields.map((f) => (
              <Col key={f.key} span={f.colSpan ?? 24}>
                <div style={{ marginBottom: 4, fontSize: 13 }}>{f.label || f.key}{f.required && <span style={{ color: '#ff4d4f' }}> *</span>}</div>
                {renderWidgetPreview(f, { disabled: false })}
              </Col>
            ))}
            {!visibleFields.length && <Col span={24}><Typography.Text type="secondary">还没有可见字段</Typography.Text></Col>}
          </Row>
        )}
      </Drawer>
    </div>
  );
}
