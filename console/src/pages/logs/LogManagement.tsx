import { useEffect, useState } from 'react';
import {
  Card, Tabs, Table, Tag, Space, Button, Input, Select, DatePicker, Typography, App, Modal,
} from 'antd';
import { ReloadOutlined, SearchOutlined, DownloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useProject } from '../../context/ProjectContext';
import {
  fetchLogModules, fetchSystemLogs, fetchWritebackLogs, fetchSchedulerLogs,
  fetchExportLogs, fetchImportLogs, fetchWritebackFieldChanges,
} from '../../api';
import type {
  SystemLogItem, WritebackLogItem, SchedulerLogItem, ExportLogItem, ImportLogItem, FieldChangeItem, LogQuery,
} from '../../api/types';

const PAGE_SIZE = 20;
const errText = (e: any): string => e?.response?.data?.detail || e?.message || '加载失败';

const statusTag = (s?: string | null) => {
  const v = (s || '').toLowerCase();
  if (['success', 'completed', 'ok'].includes(v)) return <Tag color="green">成功</Tag>;
  if (['failed', 'error', 'fail'].includes(v)) return <Tag color="red">失败</Tag>;
  if (['partial', 'partially', 'running'].includes(v)) return <Tag color="orange">{s}</Tag>;
  return <Tag>{s || '—'}</Tag>;
};

const rangeToParams = (r: any): Partial<LogQuery> => {
  if (!r || !r[0] || !r[1]) return {};
  return { start_time: r[0].format('YYYY-MM-DDTHH:mm:ss'), end_time: r[1].format('YYYY-MM-DDTHH:mm:ss') };
};

const fmt = (t?: string | null) => (t ? dayjs(t).format('YYYY-MM-DD HH:mm:ss') : '—');

// 当前筛选结果导出 CSV(带 BOM 防 Excel 中文乱码)。
function exportCsv(filename: string, headers: string[], rows: (string | number | null | undefined)[][]) {
  const esc = (v: any) => {
    const s = v == null ? '' : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const csv = [headers, ...rows].map((r) => r.map(esc).join(',')).join('\n');
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

/** 通用分页拉取 hook:filters 变即重置到第 1 页重拉。 */
function usePagedLogs<T>(
  loader: (q: LogQuery) => Promise<{ total: number; items: T[] }>,
  baseQuery: LogQuery,
) {
  const { message } = App.useApp();
  const [rows, setRows] = useState<T[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const key = JSON.stringify(baseQuery);

  const run = (p: number) => {
    setLoading(true);
    loader({ ...baseQuery, page: p, page_size: PAGE_SIZE })
      .then((r) => { setRows(r.items); setTotal(r.total); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  };
  useEffect(() => { setPage(1); run(1); /* eslint-disable-next-line */ }, [key]);

  return {
    rows, total, loading, page,
    go: (p: number) => { setPage(p); run(p); },
    reload: () => run(page),
    // 导出当前筛选(最多 2000 条)
    fetchAll: () => loader({ ...baseQuery, page: 1, page_size: 2000 }).then((r) => r.items),
  };
}

const stamp = () => dayjs().format('YYYYMMDD-HHmm');

// ── 系统操作日志 ──
function SystemLogTab({ projectId }: { projectId?: number }) {
  const [modules, setModules] = useState<string[]>([]);
  const [draft, setDraft] = useState<{ module?: string; status?: string; operator?: string; target?: string; range?: any }>({});
  const [q, setQ] = useState<LogQuery>({ project_id: projectId });
  useEffect(() => { fetchLogModules().then(setModules).catch(() => {}); }, []);
  useEffect(() => { setQ((p) => ({ ...p, project_id: projectId })); }, [projectId]);

  const apply = () => setQ({
    project_id: projectId,
    operation_module: draft.module || undefined,
    operation_status: draft.status || undefined,
    operator_user: draft.operator?.trim() || undefined,
    target_name: draft.target?.trim() || undefined,
    ...rangeToParams(draft.range),
  });
  const reset = () => { setDraft({}); setQ({ project_id: projectId }); };

  const { rows, total, loading, page, go, reload, fetchAll } = usePagedLogs<SystemLogItem>(fetchSystemLogs, q);
  const doExport = async () => exportCsv(`系统操作日志-${stamp()}.csv`,
    ['时间', '模块', '操作', '对象', '说明', '操作人', '状态', 'IP', '请求'],
    (await fetchAll()).map((r) => [fmt(r.created_at), r.operation_module, r.operation_type,
      r.target_name || r.target_code, r.operation_message, r.operator_user, r.operation_status,
      r.operator_ip, `${r.request_method || ''} ${r.request_path || ''}`.trim()]));

  const columns: ColumnsType<SystemLogItem> = [
    { title: '时间', dataIndex: 'created_at', width: 170, render: fmt },
    { title: '模块', dataIndex: 'operation_module', width: 110, render: (v) => <Tag color="blue">{v}</Tag> },
    { title: '操作', dataIndex: 'operation_type', width: 130 },
    { title: '对象', dataIndex: 'target_name', ellipsis: true, render: (v, r) => v || r.target_code || '—' },
    { title: '说明', dataIndex: 'operation_message', ellipsis: true, render: (v) => v || '—' },
    { title: '操作人', dataIndex: 'operator_user', width: 110 },
    { title: '状态', dataIndex: 'operation_status', width: 80, render: statusTag },
  ];

  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select allowClear placeholder="模块" style={{ width: 130 }} value={draft.module}
          onChange={(v) => setDraft((d) => ({ ...d, module: v }))}
          options={modules.map((m) => ({ value: m, label: m }))} />
        <Select allowClear placeholder="状态" style={{ width: 110 }} value={draft.status}
          onChange={(v) => setDraft((d) => ({ ...d, status: v }))}
          options={[{ value: 'success', label: '成功' }, { value: 'failed', label: '失败' }]} />
        <Input allowClear placeholder="操作人" style={{ width: 130 }} value={draft.operator}
          onChange={(e) => setDraft((d) => ({ ...d, operator: e.target.value }))} onPressEnter={apply} />
        <Input allowClear placeholder="对象名" style={{ width: 150 }} value={draft.target}
          onChange={(e) => setDraft((d) => ({ ...d, target: e.target.value }))} onPressEnter={apply} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={reload} />
        <Button icon={<DownloadOutlined />} onClick={doExport} disabled={!total}>导出</Button>
      </Space>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        expandable={{
          expandedRowRender: (r) => (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {r.request_method} {r.request_path} · IP {r.operator_ip || '—'} · 对象ID {r.target_id ?? '—'}
            </Typography.Text>
          ),
        }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: go, showTotal: (t) => `共 ${t} 条` }} />
    </>
  );
}

// ── 数据回写日志 ──
function WritebackLogTab({ projectId }: { projectId?: number }) {
  const [draft, setDraft] = useState<{ table?: string; status?: string; operator?: string; range?: any }>({});
  const [q, setQ] = useState<LogQuery>({ project_id: projectId });
  useEffect(() => { setQ((p) => ({ ...p, project_id: projectId })); }, [projectId]);

  const apply = () => setQ({
    project_id: projectId,
    table_name: draft.table?.trim() || undefined,
    writeback_status: draft.status || undefined,
    operator_user: draft.operator?.trim() || undefined,
    ...rangeToParams(draft.range),
  });
  const reset = () => { setDraft({}); setQ({ project_id: projectId }); };

  const { rows, total, loading, page, go, reload, fetchAll } = usePagedLogs<WritebackLogItem>(fetchWritebackLogs, q);
  const [fcRow, setFcRow] = useState<WritebackLogItem | null>(null);
  const doExport = async () => exportCsv(`数据回写日志-${stamp()}.csv`,
    ['时间', '表', '批次号', '成功行', '失败行', '新增', '更新', '删除', '操作人', '状态', '消息'],
    (await fetchAll()).map((r) => [fmt(r.finished_at || r.created_at), r.table_alias || r.table_name,
      r.writeback_batch_no, r.success_row_count ?? 0, r.failed_row_count ?? 0, r.inserted_row_count ?? 0,
      r.updated_row_count ?? 0, r.deleted_row_count ?? 0, r.operator_user, r.writeback_status, r.writeback_message]));

  const columns: ColumnsType<WritebackLogItem> = [
    { title: '时间', dataIndex: 'created_at', width: 170, render: (v, r) => fmt(r.finished_at || v) },
    { title: '表', dataIndex: 'table_alias', ellipsis: true, render: (v, r) => v || r.table_name || '—' },
    { title: '批次号', dataIndex: 'writeback_batch_no', width: 150, ellipsis: true, render: (v) => v || '—' },
    {
      title: '行数(成功/失败)', key: 'rows', width: 150,
      render: (_, r) => <span><Typography.Text type="success">{r.success_row_count ?? 0}</Typography.Text>
        {' / '}<Typography.Text type={r.failed_row_count ? 'danger' : 'secondary'}>{r.failed_row_count ?? 0}</Typography.Text></span>,
    },
    { title: '新增/更新', key: 'iu', width: 110, render: (_, r) => `${r.inserted_row_count ?? 0} / ${r.updated_row_count ?? 0}` },
    { title: '操作人', dataIndex: 'operator_user', width: 110, render: (v) => v || '—' },
    { title: '状态', dataIndex: 'writeback_status', width: 90, render: statusTag },
    { title: '明细', key: 'fc', width: 80, fixed: 'right',
      render: (_, r) => <Button size="small" type="link" onClick={() => setFcRow(r)}>字段变更</Button> },
  ];

  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input allowClear placeholder="表名" style={{ width: 150 }} value={draft.table}
          onChange={(e) => setDraft((d) => ({ ...d, table: e.target.value }))} onPressEnter={apply} />
        <Select allowClear placeholder="状态" style={{ width: 120 }} value={draft.status}
          onChange={(v) => setDraft((d) => ({ ...d, status: v }))}
          options={[{ value: 'success', label: '成功' }, { value: 'failed', label: '失败' }, { value: 'partial', label: '部分' }]} />
        <Input allowClear placeholder="操作人" style={{ width: 130 }} value={draft.operator}
          onChange={(e) => setDraft((d) => ({ ...d, operator: e.target.value }))} onPressEnter={apply} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={reload} />
        <Button icon={<DownloadOutlined />} onClick={doExport} disabled={!total}>导出</Button>
      </Space>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        expandable={{ expandedRowRender: (r) => (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            数据源 {r.datasource_name || '—'} · 总 {r.total_row_count ?? 0} 行 · 删除 {r.deleted_row_count ?? 0} · 备份版本 {r.backup_version_no ?? '—'} · {r.writeback_message || ''}
          </Typography.Text>
        ) }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: go, showTotal: (t) => `共 ${t} 条` }} />
      <FieldChangesModal row={fcRow} onClose={() => setFcRow(null)} />
    </>
  );
}

// 回写逐字段变更钻取
function FieldChangesModal({ row, onClose }: { row: WritebackLogItem | null; onClose: () => void }) {
  const { message } = App.useApp();
  const [rows, setRows] = useState<FieldChangeItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!row) return;
    setLoading(true);
    fetchWritebackFieldChanges(row.id, { page: 1, page_size: 200 })
      .then((r) => { setRows(r.items); setTotal(r.total); })
      .catch((e) => message.error(errText(e)))
      .finally(() => setLoading(false));
  }, [row]);
  const columns: ColumnsType<FieldChangeItem> = [
    { title: '主键', dataIndex: 'row_pk_value', width: 120, ellipsis: true, render: (v) => v || '—' },
    { title: '字段', dataIndex: 'field_name', width: 140, ellipsis: true },
    { title: '原值', dataIndex: 'old_value', ellipsis: true, render: (v) => v ?? <Typography.Text type="secondary">空</Typography.Text> },
    { title: '新值', dataIndex: 'new_value', ellipsis: true, render: (v) => v ?? <Typography.Text type="secondary">空</Typography.Text> },
    { title: '类型', dataIndex: 'change_type', width: 80, render: (v) => <Tag>{v || '—'}</Tag> },
  ];
  return (
    <Modal open={!!row} onCancel={onClose} footer={null} width={760}
      title={`字段变更明细 · ${row?.table_alias || row?.table_name || ''}${row?.writeback_batch_no ? ` (${row.writeback_batch_no})` : ''}`}>
      <Table rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns}
        pagination={false} scroll={{ y: 420 }}
        locale={{ emptyText: '无逐字段变更记录(可能是整行插入或未记录明细)' }} />
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>共 {total} 条{total > 200 ? '(仅显示前 200 条)' : ''}</Typography.Text>
    </Modal>
  );
}

// ── 定时任务日志(仅管理员可见) ──
function SchedulerLogTab() {
  const [draft, setDraft] = useState<{ name?: string; status?: string; range?: any }>({});
  const [q, setQ] = useState<LogQuery>({});

  const apply = () => setQ({
    task_name: draft.name?.trim() || undefined,
    status: draft.status || undefined,
    ...rangeToParams(draft.range),
  });
  const reset = () => { setDraft({}); setQ({}); };

  const { rows, total, loading, page, go, reload, fetchAll } = usePagedLogs<SchedulerLogItem>(fetchSchedulerLogs, q);
  const doExport = async () => exportCsv(`定时任务日志-${stamp()}.csv`,
    ['开始', '任务', '类型', '状态', '结果', '结束'],
    (await fetchAll()).map((r) => [fmt(r.started_at), r.task_name, r.task_type, r.status,
      r.result_summary || r.error_message, fmt(r.finished_at)]));

  const columns: ColumnsType<SchedulerLogItem> = [
    { title: '开始', dataIndex: 'started_at', width: 170, render: fmt },
    { title: '任务', dataIndex: 'task_name', ellipsis: true },
    { title: '类型', dataIndex: 'task_type', width: 120, render: (v) => v ? <Tag>{v}</Tag> : '—' },
    { title: '结果', dataIndex: 'result_summary', ellipsis: true, render: (v, r) => v || r.error_message || '—' },
    { title: '结束', dataIndex: 'finished_at', width: 170, render: fmt },
    { title: '状态', dataIndex: 'status', width: 90, render: statusTag },
  ];

  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input allowClear placeholder="任务名" style={{ width: 160 }} value={draft.name}
          onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} onPressEnter={apply} />
        <Select allowClear placeholder="状态" style={{ width: 120 }} value={draft.status}
          onChange={(v) => setDraft((d) => ({ ...d, status: v }))}
          options={[{ value: 'success', label: '成功' }, { value: 'failed', label: '失败' }, { value: 'running', label: '运行中' }]} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={reload} />
        <Button icon={<DownloadOutlined />} onClick={doExport} disabled={!total}>导出</Button>
      </Space>
      <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
        定时任务日志仅管理员可见。
      </Typography.Text>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: go, showTotal: (t) => `共 ${t} 条` }} />
    </>
  );
}

// ── 数据导入日志 ──
function ImportLogTab({ projectId }: { projectId?: number }) {
  const [draft, setDraft] = useState<{ table?: string; status?: string; operator?: string; range?: any }>({});
  const [q, setQ] = useState<LogQuery>({ project_id: projectId });
  useEffect(() => { setQ((p) => ({ ...p, project_id: projectId })); }, [projectId]);
  const apply = () => setQ({
    project_id: projectId,
    table_name: draft.table?.trim() || undefined,
    operator_user: draft.operator?.trim() || undefined,
    ...(draft.status ? { validation_status: draft.status } : {}),
    ...rangeToParams(draft.range),
  } as LogQuery);
  const reset = () => { setDraft({}); setQ({ project_id: projectId }); };

  const { rows, total, loading, page, go, reload, fetchAll } = usePagedLogs<ImportLogItem>(fetchImportLogs, q);
  const doExport = async () => exportCsv(`数据导入日志-${stamp()}.csv`,
    ['时间', '表', '文件', '总行', '通过', '警告', '失败', '差异', '校验', '导入', '操作人'],
    (await fetchAll()).map((r) => [fmt(r.created_at), r.table_alias || r.table_name, r.import_file_name,
      r.total_row_count ?? 0, r.passed_row_count ?? 0, r.warning_row_count ?? 0, r.failed_row_count ?? 0,
      r.diff_row_count ?? 0, r.validation_status, r.import_status, r.operator_user]));

  const columns: ColumnsType<ImportLogItem> = [
    { title: '时间', dataIndex: 'created_at', width: 170, render: fmt },
    { title: '表', dataIndex: 'table_alias', ellipsis: true, render: (v, r) => v || r.table_name || '—' },
    { title: '文件', dataIndex: 'import_file_name', ellipsis: true, render: (v) => v || '—' },
    { title: '总/通过/失败', key: 'rows', width: 140,
      render: (_, r) => `${r.total_row_count ?? 0} / ${r.passed_row_count ?? 0} / ${r.failed_row_count ?? 0}` },
    { title: '校验', dataIndex: 'validation_status', width: 90, render: statusTag },
    { title: '导入', dataIndex: 'import_status', width: 90, render: statusTag },
    { title: '操作人', dataIndex: 'operator_user', width: 110, render: (v) => v || '—' },
  ];
  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input allowClear placeholder="表名" style={{ width: 150 }} value={draft.table}
          onChange={(e) => setDraft((d) => ({ ...d, table: e.target.value }))} onPressEnter={apply} />
        <Select allowClear placeholder="校验状态" style={{ width: 120 }} value={draft.status}
          onChange={(v) => setDraft((d) => ({ ...d, status: v }))}
          options={[{ value: 'passed', label: '通过' }, { value: 'warning', label: '警告' }, { value: 'failed', label: '失败' }]} />
        <Input allowClear placeholder="操作人" style={{ width: 130 }} value={draft.operator}
          onChange={(e) => setDraft((d) => ({ ...d, operator: e.target.value }))} onPressEnter={apply} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={reload} />
        <Button icon={<DownloadOutlined />} onClick={doExport} disabled={!total}>导出</Button>
      </Space>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        expandable={{ expandedRowRender: (r) => (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            数据源 {r.datasource_name || '—'} · 批次 {r.import_batch_no || '—'} · 差异 {r.diff_row_count ?? 0} 行 · {r.validation_message || ''}
          </Typography.Text>
        ) }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: go, showTotal: (t) => `共 ${t} 条` }} />
    </>
  );
}

// ── 模板导出日志 ──
function ExportLogTab({ projectId }: { projectId?: number }) {
  const [draft, setDraft] = useState<{ table?: string; operator?: string; range?: any }>({});
  const [q, setQ] = useState<LogQuery>({ project_id: projectId });
  useEffect(() => { setQ((p) => ({ ...p, project_id: projectId })); }, [projectId]);
  const apply = () => setQ({
    project_id: projectId,
    table_name: draft.table?.trim() || undefined,
    operator_user: draft.operator?.trim() || undefined,
    ...rangeToParams(draft.range),
  });
  const reset = () => { setDraft({}); setQ({ project_id: projectId }); };

  const { rows, total, loading, page, go, reload, fetchAll } = usePagedLogs<ExportLogItem>(fetchExportLogs, q);
  const doExport = async () => exportCsv(`模板导出日志-${stamp()}.csv`,
    ['时间', '表', '类型', '行数', '字段数', '模板版本', '文件', '操作人'],
    (await fetchAll()).map((r) => [fmt(r.created_at), r.table_alias || r.table_name, r.export_type,
      r.row_count ?? 0, r.field_count ?? 0, r.template_version, r.file_name, r.operator_user]));

  const columns: ColumnsType<ExportLogItem> = [
    { title: '时间', dataIndex: 'created_at', width: 170, render: fmt },
    { title: '表', dataIndex: 'table_alias', ellipsis: true, render: (v, r) => v || r.table_name || '—' },
    { title: '类型', dataIndex: 'export_type', width: 100, render: (v) => v ? <Tag color="blue">{v}</Tag> : '—' },
    { title: '行数', dataIndex: 'row_count', width: 90, render: (v) => v ?? 0 },
    { title: '字段数', dataIndex: 'field_count', width: 90, render: (v) => v ?? 0 },
    { title: '文件', dataIndex: 'file_name', ellipsis: true, render: (v) => v || '—' },
    { title: '操作人', dataIndex: 'operator_user', width: 110, render: (v) => v || '—' },
  ];
  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input allowClear placeholder="表名" style={{ width: 150 }} value={draft.table}
          onChange={(e) => setDraft((d) => ({ ...d, table: e.target.value }))} onPressEnter={apply} />
        <Input allowClear placeholder="操作人" style={{ width: 130 }} value={draft.operator}
          onChange={(e) => setDraft((d) => ({ ...d, operator: e.target.value }))} onPressEnter={apply} />
        <DatePicker.RangePicker showTime value={draft.range}
          onChange={(v) => setDraft((d) => ({ ...d, range: v }))} />
        <Button type="primary" icon={<SearchOutlined />} onClick={apply}>查询</Button>
        <Button onClick={reset}>重置</Button>
        <Button icon={<ReloadOutlined />} onClick={reload} />
        <Button icon={<DownloadOutlined />} onClick={doExport} disabled={!total}>导出</Button>
      </Space>
      <Table rowKey="id" size="middle" loading={loading} dataSource={rows} columns={columns}
        scroll={{ x: 'max-content' }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
          onChange: go, showTotal: (t) => `共 ${t} 条` }} />
    </>
  );
}

export default function LogManagement() {
  const { currentProjectId } = useProject();
  return (
    <Card
      title={<Space><Typography.Text strong>日志管理</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>系统操作 / 数据回写 / 定时任务 审计留痕</Typography.Text></Space>}
    >
      <Tabs
        items={[
          { key: 'system', label: '系统操作日志', children: <SystemLogTab projectId={currentProjectId ?? undefined} /> },
          { key: 'writeback', label: '数据回写日志', children: <WritebackLogTab projectId={currentProjectId ?? undefined} /> },
          { key: 'import', label: '数据导入日志', children: <ImportLogTab projectId={currentProjectId ?? undefined} /> },
          { key: 'export', label: '模板导出日志', children: <ExportLogTab projectId={currentProjectId ?? undefined} /> },
          { key: 'scheduler', label: '定时任务日志', children: <SchedulerLogTab /> },
        ]}
      />
    </Card>
  );
}
