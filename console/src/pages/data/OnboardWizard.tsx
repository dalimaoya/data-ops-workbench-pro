import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import { Modal, Steps, Select, Table, Tag, Space, Input, Typography, TreeSelect, Button, App, Alert } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchRemoteTables, fetchDatabases, onboardTables, batchManageTables, batchConfirm } from '../../api';
import type { Datasource, FolderNode, RemoteTable, BatchTableResult } from '../../api/types';
import { useProject } from '../../context/ProjectContext';


interface Props {
  open: boolean;
  datasources: Datasource[];
  folders: FolderNode[];
  defaultFolderId: number | null;
  presetDsId?: number | null; // 从「数据源·初始化」进入时预选数据源并直接拉库
  onClose: () => void;
  onOnboard: () => void; // 纳管完成 → 通知父级重载列表
}

// 从 AI 结果取某字段的中文名建议(property=display_name)。
const aiDisplayName = (r: BatchTableResult | undefined, fname: string): string | undefined =>
  r?.ai_suggestions?.[fname]?.find((x) => x.property === 'display_name')?.value as string | undefined;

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
  const { currentProjectId } = useProject();
  const [step, setStep] = useState(0);
  // AI 批量识别结果(by table_name);为空时回退本地规则识别。
  const [aiResults, setAiResults] = useState<Record<string, BatchTableResult>>({});
  const [aiLoading, setAiLoading] = useState(false);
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
      setStep(0); setDbs([]); setDbName(undefined); setRemote(null); setPicked([]); setKw(''); setFolderId(defaultFolderId); setNames({}); setAiResults({});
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
    const folder = folderId === -1 ? null : folderId;
    const aiList = picked.map((tn) => aiResults[tn]).filter(Boolean) as BatchTableResult[];
    setOnboarding(true);
    try {
      if (aiList.length) {
        // AI 批量路径:一次写多张表 + 字段中文名(AI 识别)+ 主键/系统字段标记。
        const res = await batchConfirm({
          project_id: currentProjectId,
          folder_id: folder,
          datasource_id: ds!.id,
          db_name: dbName,
          tables: aiList.map((r) => ({
            table_name: r.table_name,
            display_name: names[r.table_name] || r.table_display_name || r.table_name,
            primary_key: r.primary_key,
            fields: r.fields.map((f) => ({ ...f, field_alias: aiDisplayName(r, f.field_name) || f.field_name })),
          })),
        });
        const ok = res?.created_tables?.length ?? aiList.length;
        const errs = res?.errors?.length ?? 0;
        message.success(`已纳管 ${ok} 张表(含 AI 字段中文名)${errs ? `,${errs} 张失败` : ''}`);
      } else {
        // 回退:无 AI 结果时走原哑创建(只命名表)。
        const chosen = (remote ?? []).filter((t) => picked.includes(t.table_name));
        await onboardTables(ds!.id, dbName, folder, chosen.map((t) => ({
          table_name: t.table_name,
          table_alias: names[t.table_name] || t.table_comment || t.table_name,
          table_comment: t.table_comment || undefined,
        })));
        message.success(`已纳管 ${chosen.length} 张表`);
      }
      onOnboard();
      onClose();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setOnboarding(false);
    }
  };

  const next = async () => {
    if (step === 0) {
      if (!dsId) { message.warning('请选择数据源'); return; }
      if (!dbName) { message.warning('请选择库'); return; }
      loadRemote(dsId);
      setStep(1);
      return;
    }
    if (step === 1) {
      if (picked.length === 0) { message.warning('请至少选择一张表'); return; }
      // AI 批量识别:表中文名 + 字段中文名 + 主键/系统字段(规则/项目记忆/LLM);失败回退本地规则。
      setAiLoading(true);
      try {
        const results = await batchManageTables({
          project_id: currentProjectId,
          folder_id: folderId === -1 ? null : folderId,
          datasource_id: ds!.id,
          db_name: dbName,
          table_names: picked,
          auto_ai_suggest: true,
        });
        const map: Record<string, BatchTableResult> = {};
        const nm: Record<string, string> = {};
        results.forEach((r) => { map[r.table_name] = r; nm[r.table_name] = r.table_display_name || r.table_name; });
        // AI 未覆盖的(已纳管被后端过滤等)用本地规则兜底命名
        (remote ?? []).filter((t) => picked.includes(t.table_name)).forEach((t) => { if (!nm[t.table_name]) nm[t.table_name] = derive(t).name; });
        setAiResults(map);
        setNames(nm);
      } catch {
        setAiResults({});
        const init: Record<string, string> = {};
        (remote ?? []).filter((t) => picked.includes(t.table_name)).forEach((t) => { init[t.table_name] = derive(t).name; });
        setNames(init);
        message.warning('AI 批量识别暂不可用,已用本地规则识别(可手动改)');
      } finally {
        setAiLoading(false);
      }
      setStep(2);
      return;
    }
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
          {step < 2 ? <Button type="primary" loading={aiLoading} onClick={next}>{step === 1 ? 'AI 识别并继续' : '下一步'}</Button>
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
          <Alert type="info" showIcon
            title="AI 已批量识别:表中文名 + 字段中文名 + 主键/系统字段"
            description="表中文名优先取库表说明字段,缺失则按 规则/项目记忆/模型 识别;字段中文名会随纳管一并写入,可在「单表明细」逐个微调。" />
          <Table
            rowKey="table_name"
            size="small"
            pagination={false}
            scroll={{ y: 240 }}
            dataSource={(remote ?? []).filter((t) => picked.includes(t.table_name))}
            columns={[
              { title: '表名', dataIndex: 'table_name', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
              {
                title: '中文名', key: 'cn', width: 190,
                render: (_: unknown, t: RemoteTable) => (
                  <Input size="small" value={names[t.table_name] ?? ''} onChange={(e) => setNames((p) => ({ ...p, [t.table_name]: e.target.value }))} />
                ),
              },
              {
                title: '字段识别', key: 'aifields', width: 130,
                render: (_: unknown, t: RemoteTable) => {
                  const r = aiResults[t.table_name];
                  if (!r) return derive(t).src === '说明字段' ? <Tag color="green">说明字段</Tag> : <Tag color="default">本地规则</Tag>;
                  const named = (r.fields ?? []).filter((f) => aiDisplayName(r, f.field_name)).length;
                  return <Space size={4}><Tag color="purple">AI</Tag><Typography.Text type="secondary" style={{ fontSize: 12 }}>{named}/{r.field_count ?? r.fields.length} 字段中文名</Typography.Text></Space>;
                },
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
