import { useEffect, useState } from 'react';
import { Modal, Steps, Input, Radio, Select, Table, Button, Space, Typography, Switch, App, Alert, Tag } from 'antd';
import { PlusOutlined, DeleteOutlined } from '@ant-design/icons';
import { useProject } from '../../context/ProjectContext';
import { createForm } from '../../api';
import type { ManagedTable, Datasource } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '创建失败';

const TYPES = [
  { value: 'text', label: '文本' }, { value: 'number', label: '数字' }, { value: 'amount', label: '金额' },
  { value: 'date', label: '日期' }, { value: 'enum', label: '枚举' },
];
type Storage = 'managed' | 'collect' | 'create';
const STORAGE_OPTS: { value: Storage; label: string; desc: string }[] = [
  { value: 'managed', label: '回写已纳管表', desc: '选一张已纳管业务表,填报直接写回它' },
  { value: 'collect', label: '平台采集', desc: '平台在采集库自动建表存填报数据' },
  { value: 'create', label: '新建表', desc: '在指定数据源新建一张表存填报数据' },
];
interface Col { key: string; label: string; type: string; required: boolean }

interface Props {
  open: boolean;
  tables: ManagedTable[];
  datasources: Datasource[];
  onClose: () => void;
  onCreated: () => void;
}

export default function FormCreateModal({ open, tables, datasources, onClose, onCreated }: Props) {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const [saving, setSaving] = useState(false);
  const [step, setStep] = useState(0);
  const [name, setName] = useState('');
  const [storage, setStorage] = useState<Storage>('managed');
  const [multiRow, setMultiRow] = useState(true);
  const [tableId, setTableId] = useState<number | undefined>();
  const [dsId, setDsId] = useState<number | undefined>();
  const [dbName, setDbName] = useState('');
  const [newTableName, setNewTableName] = useState('');
  const [cols, setCols] = useState<Col[]>([{ key: 'c1', label: '', type: 'text', required: false }]);

  useEffect(() => {
    if (open) {
      setStep(0); setName(''); setStorage('managed'); setMultiRow(true);
      setTableId(undefined); setDsId(undefined); setDbName(''); setNewTableName('');
      setCols([{ key: 'c1', label: '', type: 'text', required: false }]);
    }
  }, [open]);

  let seq = cols.length;
  const addCol = () => setCols((p) => [...p, { key: `c${++seq}_${p.length}`, label: '', type: 'text', required: false }]);
  const setCol = (key: string, patch: Partial<Col>) => setCols((p) => p.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  const delCol = (key: string) => setCols((p) => p.filter((c) => c.key !== key));

  const next = () => {
    if (step === 0 && !name.trim()) { message.warning('请输入表单名称'); return; }
    setStep(1);
  };

  const create = async () => {
    if (storage === 'managed' && !tableId) { message.warning('请选择已纳管表'); return; }
    const validCols = cols.filter((c) => c.label.trim());
    if (storage !== 'managed') {
      if (storage === 'create' && (!dsId || !dbName.trim() || !newTableName.trim())) { message.warning('请填写数据源、库名、表名'); return; }
      if (!validCols.length) { message.warning('请至少定义一个字段'); return; }
    }
    setSaving(true);
    try {
      await createForm(currentProjectId!, {
        form_name: name.trim(),
        storage_mode: storage,
        multi_row: multiRow,
        table_config_id: storage === 'managed' ? tableId : undefined,
        datasource_id: storage === 'create' ? dsId : undefined,
        table_name: storage === 'create' ? newTableName.trim() : undefined,
        fields: storage !== 'managed' ? validCols.map((c) => ({ label: c.label.trim(), type: c.type, required: c.required })) : undefined,
      });
      message.success('表单已创建为草稿');
      onClose();
      onCreated();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const colColumns = [
    { title: '中文名', dataIndex: 'label', render: (_: unknown, r: Col) => <Input size="small" value={r.label} placeholder="如:项目名称" onChange={(e) => setCol(r.key, { label: e.target.value })} /> },
    { title: '类型', dataIndex: 'type', width: 110, render: (_: unknown, r: Col) => <Select size="small" style={{ width: '100%' }} value={r.type} options={TYPES} onChange={(v) => setCol(r.key, { type: v })} /> },
    { title: '必填', dataIndex: 'required', width: 64, render: (_: unknown, r: Col) => <Switch size="small" checked={r.required} onChange={(v) => setCol(r.key, { required: v })} /> },
    { title: '', key: 'del', width: 40, render: (_: unknown, r: Col) => <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => delCol(r.key)} /> },
  ];

  return (
    <Modal title="新建表单" open={open} onCancel={onClose} width={680} destroyOnHidden
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          {step > 0 && <Button onClick={() => setStep(0)}>上一步</Button>}
          {step === 0 ? <Button type="primary" onClick={next}>下一步</Button> : <Button type="primary" loading={saving} onClick={create}>创建</Button>}
        </Space>
      }
    >
      <Steps current={step} size="small" style={{ margin: '8px 0 20px' }} items={[{ title: '基本信息 · 落点' }, { title: storage === 'managed' ? '选表' : '定义字段' }]} />

      {step === 0 && (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <div>
            <div style={{ marginBottom: 6 }}><span style={{ color: '#ff4d4f' }}>* </span>表单名称</div>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="如:周项目审批单" />
          </div>
          <div>
            <div style={{ marginBottom: 8 }}>数据落点</div>
            <Radio.Group value={storage} onChange={(e) => setStorage(e.target.value)} style={{ width: '100%' }}>
              <Space orientation="vertical" style={{ width: '100%' }}>
                {STORAGE_OPTS.map((o) => (
                  <Radio key={o.value} value={o.value} style={{ width: '100%' }}>
                    <Space><b>{o.label}</b><Typography.Text type="secondary" style={{ fontSize: 12 }}>{o.desc}</Typography.Text></Space>
                  </Radio>
                ))}
              </Space>
            </Radio.Group>
          </div>
          <div>
            <div style={{ marginBottom: 8 }}>提交粒度</div>
            <Radio.Group value={multiRow ? 'ledger' : 'single'} onChange={(e) => setMultiRow(e.target.value === 'ledger')}>
              <Space orientation="vertical">
                <Radio value="ledger"><Space><b>多条台账</b><Typography.Text type="secondary" style={{ fontSize: 12 }}>一次提交多条记录(可整块粘贴);默认</Typography.Text></Space></Radio>
                <Radio value="single"><Space><b>单条单据</b><Typography.Text type="secondary" style={{ fontSize: 12 }}>一次提交一条,走单据审核/回写</Typography.Text></Space></Radio>
              </Space>
            </Radio.Group>
          </div>
        </Space>
      )}

      {step === 1 && storage === 'managed' && (
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Alert type="info" showIcon title="选一张已纳管表,字段直接取自该表(可在设计器里再调)" />
          <Select
            style={{ width: '100%' }} showSearch optionFilterProp="label" placeholder="选择已纳管表" value={tableId} onChange={setTableId}
            options={tables.map((t) => ({ value: t.id, label: `${t.table_alias}（${t.table_name}） · ${t.datasource_name}` }))}
          />
          {tableId != null && (() => { const t = tables.find((x) => x.id === tableId)!; return (
            <Space wrap><Tag>主键 {t.primary_key_fields}</Tag><Tag>字段 {t.field_count}</Tag><Tag color="blue">{t.datasource_name}/{t.db_name}</Tag></Space>
          ); })()}
        </Space>
      )}

      {step === 1 && storage !== 'managed' && (
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          {storage === 'create' && (
            <Space wrap>
              <Select style={{ width: 220 }} placeholder="选择数据源" value={dsId} onChange={setDsId}
                options={datasources.map((d) => ({ value: d.id, label: `${d.datasource_name}（${d.db_type}）` }))} />
              <Input style={{ width: 160 }} placeholder="库名" value={dbName} onChange={(e) => setDbName(e.target.value)} />
              <Input style={{ width: 200 }} placeholder="新表名(英文)" value={newTableName} onChange={(e) => setNewTableName(e.target.value)} />
            </Space>
          )}
          <Alert type="info" showIcon title={storage === 'collect' ? '平台将在采集库按下面字段自动建表' : '平台将在所选库按下面字段新建表'} description="只填中文名 + 类型,物理列名由平台自动生成;主键 id 自增,无需定义。" />
          <Table rowKey="key" dataSource={cols} columns={colColumns} pagination={false} size="small" />
          <Button icon={<PlusOutlined />} onClick={addCol}>加字段</Button>
        </Space>
      )}
    </Modal>
  );
}
