import { useEffect, useMemo, useState } from 'react';
import { Modal, Steps, Select, Table, Tag, Space, Input, Typography, TreeSelect, Button, App, Alert } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchRemoteTables, fetchDatabases, onboardTables } from '../../api';
import type { Datasource, FolderNode, RemoteTable, ManagedTable } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '纳管失败';

interface Props {
  open: boolean;
  datasources: Datasource[];
  folders: FolderNode[];
  defaultFolderId: number | null;
  presetDsId?: number | null; // 从「数据源·初始化」进入时预选数据源并直接拉库
  onClose: () => void;
  onOnboard: (tables: ManagedTable[]) => void;
}

// 本地识别规则(说明字段缺失时兜底;真实可换 AI)
const RULES: [RegExp, string][] = [
  [/log/i, '日志'], [/dict/i, '字典'], [/account/i, '账号'], [/feedback/i, '反馈'],
  [/region/i, '区划'], [/budget/i, '预算'], [/payment/i, '支付'], [/enterprise/i, '企业'], [/price/i, '物价'],
];
function aiGuess(name: string): string {
  for (const [re, zh] of RULES) if (re.test(name)) return zh;
  return name;
}
// 优先用库表说明字段(comment),无则 AI/规则识别
function derive(t: RemoteTable): { name: string; src: '说明字段' | 'AI识别' } {
  return t.table_comment ? { name: t.table_comment, src: '说明字段' } : { name: aiGuess(t.table_name), src: 'AI识别' };
}

export default function OnboardWizard({ open, datasources, folders, defaultFolderId, presetDsId, onClose, onOnboard }: Props) {
  const { message } = App.useApp();
  const [step, setStep] = useState(0);
  const [dsId, setDsId] = useState<number | undefined>();
  const [dbs, setDbs] = useState<string[]>([]);
  const [dbName, setDbName] = useState<string | undefined>();
  const [remote, setRemote] = useState<RemoteTable[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [kw, setKw] = useState('');
  const [folderId, setFolderId] = useState<number | null>(defaultFolderId);
  const [names, setNames] = useState<Record<string, string>>({});
  const [onboarding, setOnboarding] = useState(false);

  // 选数据源后拉它的库清单(数据源可能没设默认库)。
  const onPickDs = (id: number) => {
    setDsId(id); setDbName(undefined); setDbs([]); setRemote(null);
    fetchDatabases(id)
      .then((list) => {
        setDbs(list);
        const d = datasources.find((x) => x.id === id);
        setDbName(d?.database_name || list[0]);
      })
      .catch((e) => message.error(errText(e)));
  };

  useEffect(() => {
    if (open) {
      setStep(0); setDbs([]); setDbName(undefined); setRemote(null); setPicked([]); setKw(''); setFolderId(defaultFolderId); setNames({});
      if (presetDsId != null) onPickDs(presetDsId); // 预选数据源 + 直接拉库
      else setDsId(undefined);
    }
    // onPickDs 仅在 open 触发时调用一次,无需进依赖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, defaultFolderId, presetDsId]);

  const ds = datasources.find((d) => d.id === dsId);

  const loadRemote = (id: number) => { setRemote(null); fetchRemoteTables(id, dbName).then(setRemote).catch((e) => { setRemote([]); message.error(errText(e)); }); };

  const folderTree = useMemo(() => {
    const childMap = new Map<number | null, FolderNode[]>();
    folders.forEach((f) => childMap.set(f.parent_id, [...(childMap.get(f.parent_id) ?? []), f]));
    const build = (parent: number | null): any[] =>
      (childMap.get(parent) ?? []).map((f) => ({ value: f.id, title: f.folder_name, children: build(f.id) }));
    return [{ value: -1, title: '未归类' }, ...build(null)];
  }, [folders]);

  const remoteFiltered = (remote ?? []).filter((t) => !kw || t.table_name.includes(kw) || (t.table_comment ?? '').includes(kw));

  const remoteCols: ColumnsType<RemoteTable> = [
    { title: '表名', dataIndex: 'table_name', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '备注', dataIndex: 'table_comment', render: (v) => v || <Typography.Text type="secondary">—</Typography.Text> },
    { title: '行数', dataIndex: 'row_count', width: 110, render: (v: number) => v ? v.toLocaleString() : <Typography.Text type="secondary">—</Typography.Text> },
    { title: '状态', dataIndex: 'is_managed', width: 100, render: (v) => v ? <Tag color="green">已纳管</Tag> : <Tag>未纳管</Tag> },
  ];

  const confirm = async () => {
    const chosen = (remote ?? []).filter((t) => picked.includes(t.table_name));
    const folder = folderId === -1 ? null : folderId;
    setOnboarding(true);
    try {
      const created = await onboardTables(
        ds!.id,
        dbName,
        folder,
        chosen.map((t) => ({
          table_name: t.table_name,
          table_alias: names[t.table_name] || t.table_comment || t.table_name,
          table_comment: t.table_comment || undefined,
        })),
      );
      onOnboard(created);
      message.success(`已纳管 ${created.length} 张表`);
      onClose();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setOnboarding(false);
    }
  };

  const next = () => {
    if (step === 0) { if (!dsId) { message.warning('请选择数据源'); return; } if (!dbName) { message.warning('请选择库'); return; } loadRemote(dsId); }
    if (step === 1) {
      if (picked.length === 0) { message.warning('请至少选择一张表'); return; }
      const init: Record<string, string> = {};
      (remote ?? []).filter((t) => picked.includes(t.table_name)).forEach((t) => { init[t.table_name] = derive(t).name; });
      setNames(init);
    }
    setStep((s) => s + 1);
  };

  return (
    <Modal
      title="纳管表"
      open={open}
      onCancel={onClose}
      width={720}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          {step > 0 && <Button onClick={() => setStep((s) => s - 1)}>上一步</Button>}
          {step < 2 ? <Button type="primary" onClick={next}>下一步</Button>
            : <Button type="primary" loading={onboarding} onClick={confirm}>确认纳管 ({picked.length})</Button>}
        </Space>
      }
    >
      <Steps
        current={step}
        size="small"
        style={{ margin: '8px 0 20px' }}
        items={[{ title: '选数据源' }, { title: '选远端表' }, { title: '命名 · 归入目录' }]}
      />

      {step === 0 && (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <div>
            <div style={{ marginBottom: 6 }}>数据源</div>
            <Select
              style={{ width: '100%' }} placeholder="选择数据源" value={dsId} onChange={onPickDs}
              options={datasources.map((d) => ({ value: d.id, label: `${d.datasource_name}（${d.db_type}）` }))}
            />
          </div>
          {ds && (
            <div>
              <div style={{ marginBottom: 6 }}>库 / Schema</div>
              <Select
                style={{ width: '100%' }} placeholder="选择库" value={dbName} onChange={setDbName}
                notFoundContent={dbs.length ? undefined : '加载中…'}
                options={dbs.map((db) => ({ value: db, label: db }))}
              />
            </div>
          )}
        </Space>
      )}

      {step === 1 && (
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Space style={{ justifyContent: 'space-between', width: '100%' }}>
            <Input allowClear prefix={<SearchOutlined />} placeholder="表名 / 备注" style={{ width: 240 }} value={kw} onChange={(e) => setKw(e.target.value)} />
            <Typography.Text type="secondary">已选 {picked.length} · 已纳管的不可选</Typography.Text>
          </Space>
          <Table
            rowKey="table_name"
            loading={!remote}
            dataSource={remoteFiltered}
            columns={remoteCols}
            size="small"
            pagination={{ pageSize: 8 }}
            scroll={{ y: 280 }}
            rowSelection={{
              selectedRowKeys: picked,
              onChange: (k) => setPicked(k as string[]),
              getCheckboxProps: (r) => ({ disabled: r.is_managed }),
            }}
          />
        </Space>
      )}

      {step === 2 && (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Alert type="info" showIcon title="中文名识别:优先取库表说明字段,缺失则 AI / 规则识别(均可改)" description="字段中文名同样按此策略生成,纳管后可在「单表明细」逐个微调。" />
          <Table
            rowKey="table_name"
            size="small"
            pagination={false}
            scroll={{ y: 240 }}
            dataSource={(remote ?? []).filter((t) => picked.includes(t.table_name))}
            columns={[
              { title: '表名', dataIndex: 'table_name', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
              {
                title: '中文名', key: 'cn', width: 200,
                render: (_: unknown, t: RemoteTable) => (
                  <Input size="small" value={names[t.table_name] ?? ''} onChange={(e) => setNames((p) => ({ ...p, [t.table_name]: e.target.value }))} />
                ),
              },
              {
                title: '来源', key: 'src', width: 100,
                render: (_: unknown, t: RemoteTable) => derive(t).src === '说明字段'
                  ? <Tag color="green">说明字段</Tag>
                  : <Tag color="purple">AI识别</Tag>,
              },
            ]}
          />
          <div>
            <div style={{ marginBottom: 6 }}>归入目录</div>
            <TreeSelect style={{ width: '100%' }} treeData={folderTree} treeDefaultExpandAll value={folderId ?? -1} onChange={(v) => setFolderId(v)} />
          </div>
        </Space>
      )}
    </Modal>
  );
}
