// 台账(Excel 网格)预览:把设计好的字段按列铺开 = 填报人在电脑上多行录入时的成品样子。
// 复用 FormFillPanel 同款 .fill-sheet 皮肤,只读(不可提交),给几行空样本行。
import { Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { widgetMeta, type FieldSchema } from './formSchema';
import { renderWidgetPreview } from './widgetPreview';

interface SampleRow { _id: string }

export default function LedgerPreview({ fields }: { fields: FieldSchema[] }) {
  const visible = fields.filter((f) => f.visible);
  const rows: SampleRow[] = Array.from({ length: 3 }, (_, i) => ({ _id: `r${i}` }));

  const columns: ColumnsType<SampleRow> = [
    { title: '#', key: 'idx', width: 44, fixed: 'left', render: (_v, _r, i) => <Typography.Text type="secondary">{i + 1}</Typography.Text> },
    ...visible.map((f) => ({
      title: (
        <div>
          <span style={{ fontWeight: 500 }}>
            {f.label || f.key}
            {f.required ? <span style={{ color: '#ff4d4f' }}> *</span> : null}
            {f.isPk ? <Tag color="gold" style={{ marginLeft: 4, marginInlineEnd: 0, transform: 'scale(.82)' }}>主键</Tag> : null}
          </span>
          <div style={{ fontSize: 11, fontWeight: 400, color: '#66758a' }}>{f.key} · {widgetMeta(f.widget).label}</div>
        </div>
      ),
      dataIndex: f.key,
      width: 180,
      render: () => <div style={{ pointerEvents: 'none' }}>{renderWidgetPreview(f, { size: 'small' })}</div>,
    })),
  ];

  if (!visible.length) return <Typography.Text type="secondary">还没有可见字段</Typography.Text>;

  return (
    <div className="fill-sheet">
      <Table rowKey="_id" dataSource={rows} columns={columns} pagination={false} size="small" bordered scroll={{ x: 'max-content' }} />
    </div>
  );
}
