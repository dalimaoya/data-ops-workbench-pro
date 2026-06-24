import { useCallback, useEffect, useMemo, useState } from 'react';
import { Card, Table, Tag, Space, Button, Input, Typography, Breadcrumb, App, Tooltip, Popconfirm, Alert, Dropdown, Modal } from 'antd';
import {
  ArrowLeftOutlined, EditOutlined, SaveOutlined, CloseOutlined, ReloadOutlined, SearchOutlined,
  PlusOutlined, DeleteOutlined, DownOutlined, DownloadOutlined, ClearOutlined, MoreOutlined, UploadOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate, useParams } from 'react-router-dom';
import {
  fetchTable, fetchTableData, inlineUpdateRows, deleteTableRows, fetchMaxPk, batchInsertRows,
  exportTableTemplate, clearTable,
} from '../../api';
import ImportReviseWizard from './ImportReviseWizard';

// 触发浏览器下载一个 blob。
function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}
const ymd = () => { const d = new Date(); return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`; };
import type { ManagedTable, TableDataPage, TableDataColumn, InlineRowChange } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

type RowEdit = { pk: Record<string, string>; updates: Record<string, string> };
type DraftRow = { _id: string } & Record<string, string>;
let draftSeq = 0;
const nextDraftId = () => `d${++draftSeq}`;

export default function TableDataView() {
  const { id } = useParams();
  const tableId = Number(id);
  const navigate = useNavigate();
  const { message } = App.useApp();

  const [table, setTable] = useState<ManagedTable | null>(null);
  const [data, setData] = useState<TableDataPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [kw, setKw] = useState('');
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<Record<string, RowEdit>>({});
  const [saving, setSaving] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [deleting, setDeleting] = useState(false);
  // 新增模式(行内多行录入,对齐填报工作台)
  const [adding, setAdding] = useState(false);
  const [drafts, setDrafts] = useState<DraftRow[]>([]);
  const [savingAdd, setSavingAdd] = useState(false);
  const [maxPk, setMaxPk] = useState<number | null>(null);
  // 导出 / 清空
  const [exporting, setExporting] = useState(false);
  const [clearOpen, setClearOpen] = useState(false);
  const [clearText, setClearText] = useState('');
  const [clearing, setClearing] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  const PAGE_SIZE = 20;

  const load = useCallback((p: number, q: string) => {
    setLoading(true);
    fetchTableData(tableId, { page: p, pageSize: PAGE_SIZE, keyword: q })
      .then(setData)
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  }, [tableId, message]);

  useEffect(() => { fetchTable(tableId).then(setTable); }, [tableId]);
  useEffect(() => { load(page, query); }, [load, page, query]);

  const columns = data?.columns ?? [];
  const pkFields = useMemo(() => columns.filter((c) => c.is_primary_key).map((c) => c.field_name), [columns]);
  const canEdit = !!data?.can_edit && pkFields.length > 0;
  const allowInsert = !!data?.allow_insert_rows && !!data?.can_edit;
  const allowDelete = !!data?.allow_delete_rows && !!data?.can_edit && pkFields.length > 0;
  const isEditable = (c: TableDataColumn) => !!c.is_editable && !c.is_primary_key && !c.is_system_field;
  // 单数值主键 → 新增时可自动递增
  const autoPkField = pkFields.length === 1 ? pkFields[0] : null;
  const autoPk = !!autoPkField && maxPk != null;
  // 新增录入的列:非系统列(主键含在内,数值主键留空则自动递增)
  const insertCols = useMemo(() => columns.filter((c) => !c.is_system_field), [columns]);

  const rowKey = useCallback((row: Record<string, string>) => pkFields.map((f) => row[f] ?? '').join('|'), [pkFields]);
  const pkValues = useCallback((row: Record<string, string>) => Object.fromEntries(pkFields.map((f) => [f, row[f] ?? ''])), [pkFields]);
  const cellChanged = useCallback((row: Record<string, string>, field: string) => {
    const edited = edits[rowKey(row)]?.updates?.[field];
    return edited !== undefined && edited !== (row[field] ?? '');
  }, [edits, rowKey]);

  // ── 编辑现有行 ──
  const exitEdit = () => { setEditing(false); setEdits({}); };
  const setCell = (row: Record<string, string>, field: string, value: string) => {
    const rk = rowKey(row);
    setEdits((prev) => ({ ...prev, [rk]: { pk: prev[rk]?.pk ?? pkValues(row), updates: { ...(prev[rk]?.updates ?? {}), [field]: value } } }));
  };
  const dirtyCount = Object.values(edits).filter((e) => Object.keys(e.updates).length).length;
  const saveEdit = async () => {
    const changes: InlineRowChange[] = Object.values(edits).filter((e) => Object.keys(e.updates).length).map((e) => ({ pk_values: e.pk, updates: e.updates }));
    if (!changes.length) { message.info('没有改动'); exitEdit(); return; }
    setSaving(true);
    try {
      await inlineUpdateRows(tableId, changes);
      message.success(`已保存 ${changes.length} 行改动(写前已自动备份)`);
      exitEdit(); load(page, query);
    } catch (e) { message.error(errText(e)); } finally { setSaving(false); }
  };

  // ── 删除选中行 ──
  const doDelete = async () => {
    setDeleting(true);
    try {
      await deleteTableRows(tableId, picked);
      message.success(`已删除 ${picked.length} 行(写前已自动备份)`);
      setPicked([]); load(page, query);
    } catch (e) { message.error(errText(e)); } finally { setDeleting(false); }
  };

  // ── 导出模板 / 清空表 ──
  const doExport = async () => {
    setExporting(true);
    try {
      const { blob } = await exportTableTemplate(tableId, 'all');
      // 易用文件名:中文名_物理表名_日期(回传时一眼能认出是哪张表)
      const alias = table?.table_alias || table?.table_name || `表${tableId}`;
      const name = alias === table?.table_name ? alias : `${alias}_${table?.table_name ?? ''}`;
      downloadBlob(blob, `${name}_数据模板_${ymd()}.xlsx`);
      message.success('已导出模板');
    } catch (e) { message.error(errText(e)); } finally { setExporting(false); }
  };
  const doClear = async () => {
    setClearing(true);
    try {
      await clearTable(tableId);
      message.success('已清空(写前已自动整表备份)');
      setClearOpen(false); setClearText('');
      setPage(1); load(1, query);
    } catch (e) { message.error(errText(e)); } finally { setClearing(false); }
  };

  // ── 新增模式(行内多行,对齐填报工作台) ──
  const makeBlankDraft = useCallback((): DraftRow => {
    const r: DraftRow = { _id: nextDraftId() };
    insertCols.forEach((c) => { r[c.field_name] = ''; });
    return r;
  }, [insertCols]);
  const isEmptyDraft = useCallback((r: DraftRow) => insertCols.every((c) => !(r[c.field_name] ?? '').trim()), [insertCols]);
  // 末尾保留一个空行作为录入/粘贴落点
  const withTrailingBlank = useCallback((arr: DraftRow[]): DraftRow[] => {
    let out = [...arr];
    while (out.length && isEmptyDraft(out[out.length - 1])) out = out.slice(0, -1);
    out.push(makeBlankDraft());
    return out;
  }, [isEmptyDraft, makeBlankDraft]);

  const enterAdd = async () => {
    setMaxPk(null);
    if (autoPkField) { try { setMaxPk(await fetchMaxPk(tableId)); } catch { /* 取不到就让用户手填 */ } }
    setDrafts(withTrailingBlank([]));
    setAdding(true);
  };
  const exitAdd = () => { setAdding(false); setDrafts([]); };
  const addDrafts = (n: number) => setDrafts((prev) => [...prev, ...Array.from({ length: n }, () => makeBlankDraft())]);
  const setDraftCell = (rid: string, field: string, val: string) =>
    setDrafts((prev) => withTrailingBlank(prev.map((r) => (r._id === rid ? { ...r, [field]: val } : r))));
  const delDraft = (rid: string) => setDrafts((prev) => withTrailingBlank(prev.filter((r) => r._id !== rid)));

  // 粘贴整块:从该格起向右/下铺,按需补行(对齐填报工作台)
  const handleDraftPaste = (e: React.ClipboardEvent, rid: string, field: string) => {
    const text = e.clipboardData.getData('text');
    const lines = text.replace(/\r/g, '').split('\n');
    if (lines.length && lines[lines.length - 1] === '') lines.pop();
    const grid = lines.map((l) => l.split('\t'));
    if (grid.length <= 1 && (grid[0]?.length ?? 0) <= 1) return; // 单格走默认
    e.preventDefault();
    setDrafts((prev) => {
      const next = prev.map((r) => ({ ...r }));
      const startRow = next.findIndex((r) => r._id === rid);
      if (startRow < 0) return prev;
      const startCol = insertCols.findIndex((c) => c.field_name === field);
      grid.forEach((cells, ri) => {
        const idx = startRow + ri;
        while (next.length <= idx) next.push(makeBlankDraft());
        cells.forEach((val, ci) => { const c = insertCols[startCol + ci]; if (c) next[idx][c.field_name] = val.trim(); });
      });
      return withTrailingBlank(next);
    });
    message.success(`已粘贴 ${grid.length} 行`);
  };

  const filledDrafts = drafts.filter((r) => !isEmptyDraft(r));
  const saveAdd = async () => {
    if (!filledDrafts.length) { message.warning('没有要新增的行'); return; }
    setSavingAdd(true);
    try {
      // 自动递增 id:单数值主键且该行主键留空时,顺延 maxPk+1、+2…(跳过用户手填的值)
      const used = new Set(filledDrafts.map((r) => (autoPkField ? (r[autoPkField] ?? '').trim() : '')).filter(Boolean));
      let runner = maxPk ?? 0;
      const rows = filledDrafts.map((r) => {
        const row: Record<string, string> = {};
        insertCols.forEach((c) => { const v = (r[c.field_name] ?? '').trim(); if (v !== '') row[c.field_name] = v; });
        if (autoPk && autoPkField && !row[autoPkField]) {
          do { runner += 1; } while (used.has(String(runner)));
          used.add(String(runner));
          row[autoPkField] = String(runner);
        }
        return row;
      });
      await batchInsertRows(tableId, rows);
      message.success(`已新增 ${rows.length} 行(写前已自动备份)`);
      exitAdd(); setPage(1); load(1, query);
    } catch (e) { message.error(errText(e)); } finally { setSavingAdd(false); }
  };

  // ── 现有数据表格列 ──
  const tableColumns: ColumnsType<Record<string, string>> = columns.map((c) => ({
    title: (
      <Space orientation="vertical" size={0}>
        <Space size={4}><span>{c.field_alias || c.field_name}</span>{c.is_primary_key ? <Tag color="gold" style={{ marginInlineEnd: 0 }}>PK</Tag> : null}</Space>
        <Typography.Text type="secondary" style={{ fontSize: 11, fontWeight: 400 }}>{c.field_name}</Typography.Text>
      </Space>
    ),
    dataIndex: c.field_name,
    width: 200,
    onCell: (row: Record<string, string>) => (editing && cellChanged(row, c.field_name) ? { style: { background: '#fff7e6' } } : {}),
    render: (v: string, row) => {
      if (editing && isEditable(c)) {
        const edited = edits[rowKey(row)]?.updates?.[c.field_name];
        const changed = edited !== undefined && edited !== (v ?? '');
        return (
          <Input size="small" status={changed ? 'warning' : undefined} title={changed ? `原值:${v ?? '(空)'}` : undefined}
            value={edited ?? v ?? ''} onChange={(e) => setCell(row, c.field_name, e.target.value)} />
        );
      }
      return v === '' || v == null ? <Typography.Text type="secondary">(空)</Typography.Text> : <span>{v}</span>;
    },
  }));

  // ── 新增草稿表格列 ──
  const draftColumns: ColumnsType<DraftRow> = [
    { title: '#', key: 'idx', width: 46, fixed: 'left', render: (_v, _r, i) => <Tag color="blue" style={{ marginInlineEnd: 0 }}>{i + 1}</Tag> },
    ...insertCols.map((c) => ({
      title: (
        <Space orientation="vertical" size={0}>
          <Space size={4}><span>{c.field_alias || c.field_name}</span>{c.is_primary_key ? <Tag color="gold" style={{ marginInlineEnd: 0 }}>PK</Tag> : null}</Space>
          <Typography.Text type="secondary" style={{ fontSize: 11, fontWeight: 400 }}>{c.field_name}</Typography.Text>
        </Space>
      ),
      dataIndex: c.field_name,
      width: 180,
      render: (_: unknown, r: DraftRow) => (
        <Input
          size="small"
          value={r[c.field_name] ?? ''}
          placeholder={autoPk && c.field_name === autoPkField ? '自动递增' : undefined}
          onChange={(e) => setDraftCell(r._id, c.field_name, e.target.value)}
          onPaste={(e) => handleDraftPaste(e, r._id, c.field_name)}
        />
      ),
    })),
    {
      title: '操作', key: 'op', width: 70, fixed: 'right',
      render: (_v, r) => isEmptyDraft(r)
        ? <Typography.Text type="secondary" style={{ fontSize: 12 }}>录入行</Typography.Text>
        : <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => delDraft(r._id)} />,
    },
  ];

  const titleBar = (
    <Space>
      <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => navigate('/data/tables')} />
      <span>{adding ? '新增数据' : '表数据'} · {table?.table_alias ?? ''}</span>
      <Typography.Text code style={{ fontSize: 12 }}>{table?.table_name}</Typography.Text>
      {data && !adding && <Typography.Text type="secondary" style={{ fontSize: 12 }}>共 {data.total} 行</Typography.Text>}
    </Space>
  );

  const extra = adding ? (
    <Space>
      {filledDrafts.length > 0 && <Tag color="blue">待新增 {filledDrafts.length}</Tag>}
      <Button icon={<CloseOutlined />} onClick={exitAdd} disabled={savingAdd}>取消</Button>
      <Button type="primary" icon={<SaveOutlined />} loading={savingAdd} onClick={saveAdd}>保存</Button>
    </Space>
  ) : editing ? (
    <Space>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>{dirtyCount} 行待保存</Typography.Text>
      <Button icon={<CloseOutlined />} onClick={exitEdit} disabled={saving}>取消</Button>
      <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={saveEdit}>保存</Button>
    </Space>
  ) : (
    <Space>
      <Input allowClear prefix={<SearchOutlined />} placeholder="搜索数据" style={{ width: 200 }}
        value={kw} onChange={(e) => setKw(e.target.value)} onPressEnter={() => { setPage(1); setQuery(kw); }} />
      <Button icon={<ReloadOutlined />} onClick={() => load(page, query)} />
      {picked.length > 0 && allowDelete && (
        <Popconfirm title={`删除选中的 ${picked.length} 行?`} description="将从业务表物理删除(写前自动整表备份,可在「结构 → 版本回退」恢复)。"
          okText="删除" cancelText="取消" okButtonProps={{ danger: true, loading: deleting }} onConfirm={doDelete}>
          <Button danger icon={<DeleteOutlined />}>删除选中 ({picked.length})</Button>
        </Popconfirm>
      )}
      {allowInsert && <Button icon={<PlusOutlined />} onClick={enterAdd}>新增</Button>}
      {canEdit
        ? <Button type="primary" icon={<EditOutlined />} onClick={() => setEditing(true)}>编辑</Button>
        : <Tooltip title={pkFields.length ? '无编辑权限' : '该表无主键,不支持行内编辑'}><Button icon={<EditOutlined />} disabled>编辑</Button></Tooltip>}
      <Dropdown
        menu={{
          items: [
            { key: 'export', label: '导出模板', icon: <DownloadOutlined /> },
            ...(canEdit ? [
              { key: 'import', label: '导入修订', icon: <UploadOutlined /> },
              { type: 'divider' as const },
              { key: 'clear', label: '清空数据', icon: <ClearOutlined />, danger: true },
            ] : []),
          ],
          onClick: ({ key }) => {
            if (key === 'export') doExport();
            else if (key === 'import') setImportOpen(true);
            else if (key === 'clear') { setClearText(''); setClearOpen(true); }
          },
        }}
      >
        <Button icon={<MoreOutlined />} loading={exporting}>更多 <DownOutlined /></Button>
      </Dropdown>
    </Space>
  );

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Breadcrumb items={[{ title: <a onClick={() => navigate('/data/tables')}>库表管理</a> }, { title: table?.table_alias ?? '表数据' }]} />

      <Card title={titleBar} extra={extra}>
        {adding ? (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Alert type="info" showIcon
              title="新增数据"
              description={`直接在空行录入,或从 Excel 复制整块粘到任一格——自动按需补行。${autoPk ? `主键「${autoPkField}」留空将自动递增(当前最大 ${maxPk})。` : pkFields.length ? `请填写主键(${pkFields.join('、')})。` : ''}`}
            />
            <Space.Compact>
              <Button icon={<PlusOutlined />} onClick={() => addDrafts(1)}>新增一行</Button>
              <Dropdown menu={{ items: [{ key: '5', label: '新增 5 行' }, { key: '10', label: '新增 10 行' }], onClick: ({ key }) => addDrafts(Number(key)) }}>
                <Button icon={<DownOutlined />} />
              </Dropdown>
            </Space.Compact>
            <Table rowKey="_id" dataSource={drafts} columns={draftColumns} pagination={false} size="small" scroll={{ x: 'max-content' }} />
          </Space>
        ) : (
          <>
            {editing && (
              <Typography.Paragraph type="warning" style={{ fontSize: 12, marginTop: -4 }}>
                编辑模式:仅可改非主键/非系统字段;保存会写回业务表(写前自动整表备份,可在「结构 → 版本回退」恢复)。
              </Typography.Paragraph>
            )}
            <Table
              rowKey={rowKey}
              loading={loading}
              dataSource={data?.rows ?? []}
              columns={tableColumns}
              size="small"
              scroll={{ x: 'max-content' }}
              rowSelection={allowDelete && !editing ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) } : undefined}
              pagination={{
                current: data?.page ?? page,
                pageSize: PAGE_SIZE,
                total: data?.total ?? 0,
                showSizeChanger: false,
                disabled: editing,
                showTotal: (t) => `共 ${t} 行`,
                onChange: (p) => { exitEdit(); setPage(p); },
              }}
            />
          </>
        )}
      </Card>

      <Modal
        title="清空表数据"
        open={clearOpen}
        onCancel={() => setClearOpen(false)}
        onOk={doClear}
        confirmLoading={clearing}
        okText="确认清空" cancelText="取消"
        okButtonProps={{ danger: true, disabled: clearText.trim() !== (table?.table_name ?? '') }}
      >
        <Space orientation="vertical" size={10} style={{ width: '100%', marginTop: 8 }}>
          <Alert type="error" showIcon
            title="危险操作:将物理删除该表全部数据"
            description="清空前会自动整表备份,可在「结构 → 版本回退」整表恢复。" />
          <Typography.Text>请输入表名 <Typography.Text code>{table?.table_name}</Typography.Text> 以确认:</Typography.Text>
          <Input value={clearText} onChange={(e) => setClearText(e.target.value)} placeholder={table?.table_name} allowClear />
        </Space>
      </Modal>

      <ImportReviseWizard
        open={importOpen}
        tableId={tableId}
        tableName={table?.table_name ?? ''}
        onClose={() => setImportOpen(false)}
        onDone={() => load(page, query)}
      />
    </Space>
  );
}
