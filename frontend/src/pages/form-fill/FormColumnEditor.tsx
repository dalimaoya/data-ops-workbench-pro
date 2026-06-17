import { Table, Input, Select, Switch, Button } from 'antd';
import { PlusOutlined, DeleteOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from 'react-i18next';

/**
 * Business-column editor for 平台采集 / 指定库建表 forms. The filler-facing designer
 * defines columns in business language (显示名/类型/必填); the physical column name
 * is optional (auto-generated server-side when blank). No DB-facing attributes
 * (db_data_type/主键/…) are exposed here — those are the platform's concern.
 */
export interface ColumnDef {
  _key: string;
  name: string;   // physical column name (ascii); blank -> auto fN
  label: string;  // business display name (Chinese ok)
  type: string;
  required: boolean;
}

const TYPE_OPTIONS = [
  { value: 'string', key: 'typeString' },
  { value: 'number', key: 'typeNumber' },
  { value: 'decimal', key: 'typeDecimal' },
  { value: 'date', key: 'typeDate' },
  { value: 'datetime', key: 'typeDatetime' },
  { value: 'bool', key: 'typeBool' },
  { value: 'text', key: 'typeText' },
];

let _seq = 0;
const newKey = () => `c${Date.now()}_${_seq++}`;
export const newColumn = (): ColumnDef => ({ _key: newKey(), name: '', label: '', type: 'string', required: false });

export default function FormColumnEditor({ value, onChange }: { value: ColumnDef[]; onChange: (cols: ColumnDef[]) => void }) {
  const { t } = useTranslation();
  const patch = (key: string, p: Partial<ColumnDef>) => onChange(value.map(c => (c._key === key ? { ...c, ...p } : c)));
  const columns: ColumnsType<ColumnDef> = [
    { title: '#', width: 36, render: (_v, _r, i) => i + 1 },
    {
      title: t('formColEditor.colLabel'), dataIndex: 'label',
      render: (_v, r) => <Input size="small" value={r.label} placeholder={t('formColEditor.colLabelPh')} onChange={e => patch(r._key, { label: e.target.value })} />,
    },
    {
      title: t('formColEditor.colName'), dataIndex: 'name', width: 160,
      render: (_v, r) => <Input size="small" value={r.name} placeholder={t('formColEditor.colNamePh')} onChange={e => patch(r._key, { name: e.target.value })} />,
    },
    {
      title: t('formColEditor.colType'), dataIndex: 'type', width: 110,
      render: (_v, r) => (
        <Select size="small" style={{ width: '100%' }} value={r.type}
          options={TYPE_OPTIONS.map(o => ({ value: o.value, label: t(`formColEditor.${o.key}`) }))}
          onChange={v => patch(r._key, { type: v })} />
      ),
    },
    {
      title: t('formColEditor.colRequired'), dataIndex: 'required', width: 56, align: 'center',
      render: (_v, r) => <Switch size="small" checked={r.required} onChange={v => patch(r._key, { required: v })} />,
    },
    {
      title: '', width: 40,
      render: (_v, r) => <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => onChange(value.filter(c => c._key !== r._key))} />,
    },
  ];
  return (
    <div>
      <Table<ColumnDef> rowKey="_key" size="small" pagination={false} columns={columns} dataSource={value}
        scroll={{ y: 240 }} locale={{ emptyText: t('formColEditor.empty') }} />
      <Button size="small" icon={<PlusOutlined />} onClick={() => onChange([...value, newColumn()])} style={{ marginTop: 8 }}>
        {t('formColEditor.addCol')}
      </Button>
    </div>
  );
}
