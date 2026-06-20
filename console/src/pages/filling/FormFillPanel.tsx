import { useEffect, useMemo, useState } from 'react';
import { Input, Space, Button, Typography, Alert, Skeleton, Table, Tag, App, Dropdown } from 'antd';
import { PlusOutlined, DeleteOutlined, SendOutlined, EditOutlined, LockOutlined, DownOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchFormDesign, fetchFormRows, submitFormFill } from '../../api';
import type { DesignField, FormItem } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '提交失败';
// 台账行:控制字段(_*) + 动态数据列(field_key→字符串值)。数据列动态 keyed,用 any 容纳。
interface LedgerRow { _id: string; _locked: boolean; _isNew?: boolean; [key: string]: any }

const STORAGE: Record<string, string> = { managed: '回写业务表', collect: '平台采集表', create: '新建表' };
let rowSeq = 0;
const nextId = () => `n${++rowSeq}`;

// 单张表的台账填报面板(填报工作台标签页复用,非弹窗)。粘贴直接落到单元格、按需自动加行。
export default function FormFillPanel({ form }: { form: FormItem }) {
  const { message } = App.useApp();
  const [fields, setFields] = useState<DesignField[] | null>(null);
  const [rows, setRows] = useState<LedgerRow[]>([]);
  const [errors, setErrors] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);

  const visible = useMemo(() => (fields ?? []).filter((f) => f.is_visible), [fields]);
  const pkVisible = useMemo(() => visible.filter((f) => f.is_pk), [visible]);
  // 单列整数主键 → 平台回写时自动顺序分配(对齐后端 _single_integer_pk),填报无需录入。
  const autoPkKey = useMemo(() => {
    const pks = (fields ?? []).filter((f) => f.is_pk);
    return pks.length === 1 && /int|serial/i.test(pks[0].db_type || '') ? pks[0].field_key : null;
  }, [fields]);
  const multiRow = !!form.multi_row_enabled;

  const makeBlank = (vis: DesignField[]): LedgerRow => {
    const r = { _id: nextId(), _locked: false, _isNew: true } as LedgerRow;
    vis.forEach((f) => { r[f.field_key] = ''; });
    return r;
  };
  const isEmptyDraft = (r: LedgerRow, vis: DesignField[]) => vis.every((f) => !(r[f.field_key] ?? '').trim());
  // 末尾始终保留一个空草稿行作为录入/粘贴落点
  const withTrailingBlank = (arr: LedgerRow[], vis: DesignField[]) => {
    const history = arr.filter((r) => !r._isNew);
    let drafts = arr.filter((r) => r._isNew);
    while (drafts.length && isEmptyDraft(drafts[drafts.length - 1], vis)) drafts = drafts.slice(0, -1);
    drafts.push(makeBlank(vis));
    return [...history, ...drafts];
  };

  useEffect(() => {
    setFields(null); setRows([]); setErrors(new Set());
    Promise.all([fetchFormDesign(form.id), fetchFormRows(form.id)]).then(([fs, rs]) => {
      const vis = fs.filter((f) => f.is_visible);
      setFields(fs);
      setRows(withTrailingBlank(rs.map((r, i) => ({ _id: `h${i}`, _locked: true, ...r })), vis));
    });
  }, [form.id]);

  const addRows = (n: number) => setRows((prev) => [...prev, ...Array.from({ length: n }, () => makeBlank(visible))]);

  const setCell = (id: string, key: string, val: string) => {
    setRows((prev) => prev.map((r) => (r._id === id ? { ...r, [key]: val } : r)));
    setErrors((prev) => { if (!prev.has(id + '::' + key)) return prev; const n = new Set(prev); n.delete(id + '::' + key); return n; });
  };
  const toggleLock = (id: string) => setRows((prev) => prev.map((r) => (r._id === id ? { ...r, _locked: !r._locked } : r)));
  const delRow = (id: string) => setRows((prev) => withTrailingBlank(prev.filter((r) => r._id !== id), visible));

  // 直接在单元格粘贴整块:从该格起向右/下铺,按需追加行
  const handlePaste = (e: React.ClipboardEvent, rowId: string, fieldKey: string) => {
    const text = e.clipboardData.getData('text');
    const lines = text.replace(/\r/g, '').split('\n');
    if (lines.length && lines[lines.length - 1] === '') lines.pop();
    const grid = lines.map((l) => l.split('\t'));
    if (grid.length <= 1 && (grid[0]?.length ?? 0) <= 1) return; // 单格 → 走默认粘贴
    e.preventDefault();
    setRows((prev) => {
      const history = prev.filter((r) => !r._isNew);
      let drafts = prev.filter((r) => r._isNew).map((r) => ({ ...r }));
      const startRow = drafts.findIndex((r) => r._id === rowId);
      if (startRow < 0) return prev;
      const startCol = visible.findIndex((f) => f.field_key === fieldKey);
      grid.forEach((cells, ri) => {
        const idx = startRow + ri;
        while (drafts.length <= idx) drafts.push(makeBlank(visible));
        cells.forEach((val, ci) => { const f = visible[startCol + ci]; if (f && !f.is_readonly) drafts[idx][f.field_key] = val.trim(); });
      });
      return withTrailingBlank([...history, ...drafts], visible);
    });
    message.success(`已粘贴 ${grid.length} 行`);
  };

  const historyCount = rows.filter((r) => !r._isNew).length;
  const filledDrafts = rows.filter((r) => r._isNew && visible.some((f) => (r[f.field_key] ?? '').trim()));
  const editedHistory = rows.filter((r) => !r._isNew && !r._locked);
  const newCount = filledDrafts.length;
  const editCount = editedHistory.length;

  const columns: ColumnsType<LedgerRow> = [
    {
      title: '#', key: 'idx', width: 48, fixed: 'left',
      render: (_v, r, i) => r._isNew ? <Tag color="blue" style={{ marginInlineEnd: 0 }}>新</Tag> : <Typography.Text type="secondary">{i + 1}</Typography.Text>,
    },
    ...visible.map((f) => ({
      title: (
        <Space orientation="vertical" size={0}>
          <span>{f.label}{f.is_required && f.field_key !== autoPkKey ? <span style={{ color: '#ff4d4f' }}> *</span> : null}{f.is_pk ? <Tag color="gold" style={{ marginLeft: 4, marginInlineEnd: 0, transform: 'scale(0.82)' }}>主键</Tag> : null}</span>
          <Typography.Text type="secondary" style={{ fontSize: 11, fontWeight: 400 }}>{f.field_key}</Typography.Text>
        </Space>
      ),
      dataIndex: f.field_key,
      width: 170,
      render: (_: unknown, r: LedgerRow) => {
        const autoPk = f.field_key === autoPkKey && r._isNew; // 新增行的自增主键由平台分配
        return (
          <Input
            size="small"
            variant={r._locked ? 'borderless' : 'outlined'}
            status={errors.has(r._id + '::' + f.field_key) ? 'error' : undefined}
            value={r[f.field_key] ?? ''}
            placeholder={autoPk ? '自动分配' : undefined}
            disabled={r._locked || !!f.is_readonly || autoPk}
            onChange={(e) => setCell(r._id, f.field_key, e.target.value)}
            onPaste={(e) => handlePaste(e, r._id, f.field_key)}
          />
        );
      },
    })),
    {
      title: '操作', key: 'op', width: 80, fixed: 'right',
      render: (_v, r) => r._isNew
        ? (isEmptyDraft(r, visible) ? <Typography.Text type="secondary" style={{ fontSize: 12 }}>录入行</Typography.Text> : <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => delRow(r._id)} />)
        : r._locked
          ? <Button size="small" type="text" icon={<EditOutlined />} onClick={() => toggleLock(r._id)}>编辑</Button>
          : <Button size="small" type="text" icon={<LockOutlined />} onClick={() => toggleLock(r._id)}>锁定</Button>,
    },
  ];

  const buildData = (r: LedgerRow): Record<string, string> => {
    const d: Record<string, string> = {};
    visible.forEach((f) => { d[f.field_key] = String(r[f.field_key] ?? ''); });
    return d;
  };

  const reload = async () => {
    const rs = await fetchFormRows(form.id);
    setRows(withTrailingBlank(rs.map((r, i) => ({ _id: `h${i}`, _locked: true, ...r })), visible));
    setErrors(new Set());
  };

  const submit = async () => {
    const bad = new Set<string>();
    [...filledDrafts, ...editedHistory].forEach((r) => {
      // 只读字段/数字递增主键由后端生成,不参与必填校验
      visible.forEach((f) => { if (f.is_required && !f.is_readonly && f.field_key !== autoPkKey && !String(r[f.field_key] ?? '').trim()) bad.add(r._id + '::' + f.field_key); });
    });
    if (bad.size) { setErrors(bad); message.error(`有 ${bad.size} 处必填未填,请检查标红单元格`); return; }
    if (newCount + editCount === 0) { message.warning('没有新增或修改的记录'); return; }
    // 新增草稿=追加(无 pk);解锁改过的历史行=覆盖更新(带主键)
    const payload = [
      ...filledDrafts.map((r) => ({ data: buildData(r) })),
      ...editedHistory.map((r) => ({ data: buildData(r), pk: pkVisible.map((f) => String(r[f.field_key] ?? '')).join('|') })),
    ];
    setSubmitting(true);
    try {
      await submitFormFill(form.id, payload);
      message.success(`已提交「${form.form_name}」,共 ${payload.length} 条记录(待审核/回写)`);
      await reload();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSubmitting(false);
    }
  };

  if (!fields) return <Skeleton active />;

  const manualPk = pkVisible.filter((f) => f.field_key !== autoPkKey);
  const pkNote = autoPkKey
    ? '主键为数字递增列,平台自动顺序分配、新增无需填写;修改已有行点「编辑」解锁。'
    : manualPk.length
      ? `主键(${manualPk.map((f) => f.label).join('、')})需填写:留空=新增,填已有值=更新。`
      : '本表主键自增,系统自动生成、无需填写。';

  return (
    <Space orientation="vertical" size={14} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} align="start">
        <Alert
          style={{ flex: 1 }}
          type="info" showIcon
          title={<Space size={6}>{form.table_alias}<Typography.Text type="secondary" style={{ fontSize: 12 }}>{STORAGE[form.storage_mode]}</Typography.Text></Space>}
          description={`现有数据默认锁定不可改。直接在底部空行录入,或从 Excel 复制整块粘到任一格——自动按需补行。${pkNote}`}
        />
        <Button type="primary" icon={<SendOutlined />} loading={submitting} onClick={submit} style={{ marginLeft: 12 }}>提交</Button>
      </Space>

      {!multiRow && (
        <Alert type="warning" showIcon style={{ marginTop: -4 }}
          title="此表单为单行模式"
          description="台账式批量提交需「多行(台账)」模式的表单;单行表单请从任务进入逐条提交。" />
      )}

      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <Space.Compact>
          <Button icon={<PlusOutlined />} onClick={() => addRows(1)}>新增一行</Button>
          <Dropdown menu={{ items: [{ key: '5', label: '新增 5 行' }, { key: '10', label: '新增 10 行' }], onClick: ({ key }) => addRows(Number(key)) }}>
            <Button icon={<DownOutlined />} />
          </Dropdown>
        </Space.Compact>
        <Space size={12}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>现有 {historyCount} 条</Typography.Text>
          {newCount > 0 && <Tag color="blue">新增 {newCount}</Tag>}
          {editCount > 0 && <Tag color="orange">修改 {editCount}</Tag>}
        </Space>
      </Space>

      <div className="fill-sheet">
        <Table rowKey="_id" dataSource={rows} columns={columns} pagination={false} size="small" bordered scroll={{ x: 'max-content' }} rowClassName={(r) => (r._locked ? 'ledger-locked' : '')} />
      </div>
    </Space>
  );
}
