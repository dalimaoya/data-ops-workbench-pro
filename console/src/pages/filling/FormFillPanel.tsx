import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import { Input, Space, Button, Typography, Alert, Skeleton, Table, Tag, App, Dropdown, Tooltip, Upload } from 'antd';
import { PlusOutlined, DeleteOutlined, SendOutlined, EditOutlined, LockOutlined, DownOutlined, ThunderboltOutlined, SafetyCertificateOutlined, CopyOutlined, ExperimentOutlined, UploadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchFormDesign, fetchFormRows, submitFormFill, fillingSmartFill, fillingValidate, fillingPredict, parseImportFile, fetchAiValidateConfig } from '../../api';
import type { DesignField, FormItem, ValidateWarning } from '../../api/types';

// 台账行:控制字段(_*) + 动态数据列(field_key→字符串值)。数据列动态 keyed,用 any 容纳。
interface LedgerRow { _id: string; _locked: boolean; _isNew?: boolean; [key: string]: any }

const STORAGE: Record<string, string> = { managed: '回写业务表', collect: '平台采集表', create: '新建表' };
let rowSeq = 0;
const nextId = () => `n${++rowSeq}`;

// 单张表的台账填报面板(填报工作台标签页复用,非弹窗)。粘贴直接落到单元格、按需自动加行。
export default function FormFillPanel({ form, aiSmartFill, aiValidate, aiPredict, projectId }: { form: FormItem; aiSmartFill?: boolean; aiValidate?: boolean; aiPredict?: boolean; projectId?: number | null }) {
  const { message } = App.useApp();
  const [fields, setFields] = useState<DesignField[] | null>(null);
  const [rows, setRows] = useState<LedgerRow[]>([]);
  const [errors, setErrors] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const [aiFilling, setAiFilling] = useState(false);
  const [predicting, setPredicting] = useState(false);
  const [importing, setImporting] = useState(false);
  // AI 建议填充过的单元格(rowId::field_key),用于高亮;用户改动该格即取消高亮。
  const [aiCells, setAiCells] = useState<Set<string>>(new Set());
  // AI 校验:单元格告警等级(rowId::field_key → 'warning'|'error')+ 告警列表(摘要展示)。
  const [validating, setValidating] = useState(false);
  const [warnCells, setWarnCells] = useState<Map<string, 'warning' | 'error'>>(new Map());
  const [aiWarnings, setAiWarnings] = useState<ValidateWarning[]>([]);
  // AI 校验「告警行为」:'block' = 阻断提交(提交前强制校验、有疑似问题则拦截);'warn' = 仅提示。
  const [blockMode, setBlockMode] = useState(false);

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

  // AI 校验开启时读取「告警行为」(warn/block);block 表示提交前强制校验并拦截。
  useEffect(() => {
    if (!aiValidate) { setBlockMode(false); return; }
    fetchAiValidateConfig().then((c) => setBlockMode(c.warning_behavior === 'block')).catch(() => { /* 取不到配置则不阻断 */ });
  }, [aiValidate]);

  const addRows = (n: number) => setRows((prev) => [...prev, ...Array.from({ length: n }, () => makeBlank(visible))]);

  const setCell = (id: string, key: string, val: string) => {
    setRows((prev) => prev.map((r) => (r._id === id ? { ...r, [key]: val } : r)));
    setErrors((prev) => { if (!prev.has(id + '::' + key)) return prev; const n = new Set(prev); n.delete(id + '::' + key); return n; });
    setAiCells((prev) => { const k = id + '::' + key; if (!prev.has(k)) return prev; const n = new Set(prev); n.delete(k); return n; });
    setWarnCells((prev) => { const k = id + '::' + key; if (!prev.has(k)) return prev; const n = new Map(prev); n.delete(k); return n; });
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
            status={errors.has(r._id + '::' + f.field_key) ? 'error' : warnCells.get(r._id + '::' + f.field_key)}
            style={aiCells.has(r._id + '::' + f.field_key) ? { background: '#fffbe6', borderColor: '#ffd666' } : undefined}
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
    setAiCells(new Set());
    setWarnCells(new Map());
    setAiWarnings([]);
  };

  // 收集待校验/提交的行(草稿已填 + 解锁改过的历史行)与基线(历史行)。
  const buildValidatePayload = () => {
    const fieldDefs = visible.map((f) => ({
      key: f.field_key, label: f.label, type: f.db_type,
      is_pk: !!f.is_pk, is_readonly: !!f.is_readonly || f.field_key === autoPkKey,
    }));
    const submit_rows: { idx: number; data: Record<string, string> }[] = [];
    rows.forEach((r, idx) => {
      const draftFilled = r._isNew && visible.some((f) => (r[f.field_key] ?? '').trim());
      const editedHist = !r._isNew && !r._locked;
      if (draftFilled || editedHist) submit_rows.push({ idx, data: buildData(r) });
    });
    const history_rows = rows.filter((r) => !r._isNew).map((r) => buildData(r));
    return { fieldDefs, submit_rows, history_rows };
  };
  // 把告警回标到单元格(红/橙)+ 摘要列表。
  const applyWarnings = (warnings: ValidateWarning[]) => {
    setAiWarnings(warnings);
    const wc = new Map<string, 'warning' | 'error'>();
    warnings.forEach((w) => {
      const r = rows[w.row];
      if (r) wc.set(r._id + '::' + w.field_name, w.severity === 'error' ? 'error' : 'warning');
    });
    setWarnCells(wc);
  };

  // AI 智能校验:对待提交行(草稿+改动)做离群/格式/重复/跨字段检查,历史行作基线。
  // 「告警行为」为「仅提示」时只标记 + 摘要;为「阻断提交」时,提交会被拦截(见 submit)。
  const runAiValidate = async () => {
    const { fieldDefs, submit_rows, history_rows } = buildValidatePayload();
    if (!submit_rows.length) { message.warning('没有待校验的新增或修改记录'); return; }
    setValidating(true);
    try {
      const res = await fillingValidate({ fields: fieldDefs, submit_rows, history_rows });
      if (!res.enabled) { message.info('AI 已关闭,可在「智能配置 › AI 配置」开启'); return; }
      setBlockMode(res.behavior === 'block');
      applyWarnings(res.warnings);
      if (!res.warnings.length) message.success('AI 校验通过,未发现疑似问题');
      else message.warning(`AI 校验发现 ${res.warnings.length} 处疑似问题,请核对标记单元格${res.behavior === 'block' ? '(「阻断提交」已开启,未修正将无法提交)' : ''}`);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setValidating(false);
    }
  };

  // 复制上期:把现有台账(历史行)的值复制成新草稿行,供周期重复填报「带出上期值」。
  // 纯前端确定性操作,零 AI;自增主键不复制(留空由平台分配)。复制的格高亮提示核对。
  const copyLastPeriod = () => {
    const hist = rows.filter((r) => !r._isNew);
    if (!hist.length) { message.info('暂无历史台账可复制'); return; }
    const copies: LedgerRow[] = hist.map((r) => {
      const d = makeBlank(visible);
      visible.forEach((f) => { if (f.field_key !== autoPkKey && !f.is_readonly) d[f.field_key] = String(r[f.field_key] ?? ''); });
      return d;
    });
    const filled = new Set<string>();
    copies.forEach((c) => visible.forEach((f) => { if (String(c[f.field_key] ?? '').trim()) filled.add(c._id + '::' + f.field_key); }));
    setRows((prev) => withTrailingBlank([...prev, ...copies], visible));
    setAiCells((prev) => new Set([...prev, ...filled]));
    message.success(`已复制 ${copies.length} 行上期数据为草稿(已高亮),请核对修改后提交`);
  };

  // 智能导入:上传 Word/PDF/Excel/CSV → 解析抽表 → 列名匹配表单字段 → 填入草稿行。
  // 复用文档解析引擎(智能识别非 Excel),列映射在前端按字段标签/标识规范化匹配。
  const norm = (s: any) => String(s ?? '').trim().toLowerCase().replace(/\s+/g, '');
  const handleImportFile = async (file: File): Promise<boolean> => {
    setImporting(true);
    try {
      const tables = await parseImportFile(file, true);
      if (!tables.length) { message.warning('未从文件解析出表格'); return false; }
      const t = tables[0]; // 取首张表
      const data = t.all_rows ?? t.preview_rows ?? [];
      if (!data.length) { message.warning('文件没有数据行'); return false; }
      // 列名 → field_key 映射(按字段中文名 label 或 field_key 规范化匹配)
      const headerToKey: (string | null)[] = t.headers.map((h) => {
        const nh = norm(h);
        const f = visible.find((vf) => norm(vf.label) === nh || norm(vf.field_key) === nh);
        return f ? f.field_key : null;
      });
      const mapped = headerToKey.filter(Boolean).length;
      if (!mapped) { message.warning('文件列名与表单字段无法匹配,请检查表头中文名'); return false; }
      const drafts = data.map((row) => {
        const d = makeBlank(visible);
        headerToKey.forEach((fk, ci) => {
          const f = fk ? visible.find((x) => x.field_key === fk) : null;
          if (fk && f && !f.is_readonly && fk !== autoPkKey && row[ci] != null) d[fk] = String(row[ci]);
        });
        return d;
      });
      const filled = new Set<string>();
      drafts.forEach((d) => visible.forEach((f) => { if (String(d[f.field_key] ?? '').trim()) filled.add(d._id + '::' + f.field_key); }));
      setRows((prev) => withTrailingBlank([...prev, ...drafts], visible));
      setAiCells((prev) => new Set([...prev, ...filled]));
      message.success(`已从「${file.name}」导入 ${drafts.length} 行(匹配 ${mapped}/${t.headers.length} 列,已高亮)${t.truncated ? ';文件较大,仅取前 5000 行' : ''},请核对后提交`);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setImporting(false);
    }
    return false; // 阻止 antd 自动上传
  };

  // AI 预测下期:把台账历史交给大模型,预测下一期一行数据,作为草稿行加入(高亮)。
  // 需联网/本地模型;离线规则模式后端会提示切换。AI 只建议,人工核对后提交。
  const runAiPredict = async () => {
    const fieldDefs = visible.map((f) => ({
      key: f.field_key, label: f.label, type: f.db_type,
      is_pk: !!f.is_pk, is_readonly: !!f.is_readonly || f.field_key === autoPkKey,
    }));
    const history_rows = rows.filter((r) => !r._isNew).map((r) => buildData(r));
    if (history_rows.length < 2) { message.warning('历史数据太少,至少需要 2 行台账才能预测'); return; }
    setPredicting(true);
    try {
      const res = await fillingPredict({ fields: fieldDefs, history_rows, project_id: projectId });
      if (!res.enabled) { message.info(res.note || 'AI 已关闭'); return; }
      if (res.note && !Object.keys(res.predicted || {}).length) { message.info(res.note); return; }
      const pred = res.predicted || {};
      if (!Object.keys(pred).length) { message.info('模型未返回可用预测'); return; }
      const draft = makeBlank(visible);
      const filled = new Set<string>();
      visible.forEach((f) => {
        if (f.field_key === autoPkKey || f.is_readonly) return;
        const v = pred[f.field_key];
        if (v !== undefined && v !== null && String(v).trim()) { draft[f.field_key] = String(v); filled.add(draft._id + '::' + f.field_key); }
      });
      setRows((prev) => withTrailingBlank([...prev, draft], visible));
      setAiCells((prev) => new Set([...prev, ...filled]));
      message.success(`AI 已预测下期 1 行(高亮 ${filled.size} 格),请核对修改后提交`);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setPredicting(false);
    }
  };

  // AI 智能填报:把当前台账行(历史+草稿)交给规则引擎推断规律,补可编辑行的空白单元格。
  // 只建议不写库 —— 填进草稿供人工核对后再走「提交」。
  const runAiFill = async () => {
    const fieldDefs = visible.map((f) => ({
      key: f.field_key, label: f.label, type: f.db_type,
      is_pk: !!f.is_pk, is_readonly: !!f.is_readonly || f.field_key === autoPkKey,
    }));
    const payloadRows = rows.map((r) => buildData(r)); // 按 rows 顺序,row_index 据此对齐
    setAiFilling(true);
    try {
      const res = await fillingSmartFill({ fields: fieldDefs, rows: payloadRows });
      if (!res.enabled) { message.info('AI 已关闭,可在「智能配置 › AI 配置」开启'); return; }
      if (!res.suggestions.length) { message.info('未发现可推断的规律(已填样本太少或无明显规律)'); return; }
      const filledCells = new Set<string>();
      setRows((prev) => {
        const next = prev.map((r) => ({ ...r }));
        res.suggestions.forEach((s) => {
          const r = next[s.row_index];
          if (!r) return;
          const editable = r._isNew || !r._locked;          // 仅填草稿/已解锁行
          const blank = !String(r[s.field_key] ?? '').trim(); // 仅填空白格
          const f = visible.find((x) => x.field_key === s.field_key);
          const fillable = !!f && !f.is_readonly && s.field_key !== autoPkKey;
          if (editable && blank && fillable) {
            r[s.field_key] = s.value;
            filledCells.add(r._id + '::' + s.field_key);
          }
        });
        return withTrailingBlank(next, visible);
      });
      setAiCells(filledCells);
      if (filledCells.size) message.success(`AI 已建议填充 ${filledCells.size} 个单元格,请核对后提交`);
      else message.info('没有可填充的空白单元格');
    } catch (e) {
      message.error(errText(e));
    } finally {
      setAiFilling(false);
    }
  };

  const submit = async () => {
    const bad = new Set<string>();
    [...filledDrafts, ...editedHistory].forEach((r) => {
      // 只读字段/数字递增主键由后端生成,不参与必填校验
      visible.forEach((f) => { if (f.is_required && !f.is_readonly && f.field_key !== autoPkKey && !String(r[f.field_key] ?? '').trim()) bad.add(r._id + '::' + f.field_key); });
    });
    if (bad.size) { setErrors(bad); message.error(`有 ${bad.size} 处必填未填,请检查标红单元格`); return; }
    if (newCount + editCount === 0) { message.warning('没有新增或修改的记录'); return; }
    setSubmitting(true);
    try {
      // AI 校验「阻断提交」门:每次提交实时读取最新「告警行为」(不依赖挂载缓存,避免管理员中途改配置后失效)。
      // 为「阻断提交」时强制校验,有疑似问题则拦截;AI 关闭、为「仅提示」或配置/校验异常则放行,不挡正常提交。
      if (aiValidate) {
        let behavior = 'warn';
        try { behavior = (await fetchAiValidateConfig()).warning_behavior; } catch { /* 取不到配置则不阻断 */ }
        setBlockMode(behavior === 'block'); // 同步 UI 提示
        if (behavior === 'block') {
          const { fieldDefs, submit_rows, history_rows } = buildValidatePayload();
          if (submit_rows.length) {
            const res = await fillingValidate({ fields: fieldDefs, submit_rows, history_rows });
            if (res.enabled) applyWarnings(res.warnings); // 实时回标/清除告警
            if (res.enabled && res.behavior === 'block' && res.warnings.length) {
              message.error(`AI 校验发现 ${res.warnings.length} 处疑似问题,已阻断提交(AI 配置为「阻断提交」)。请修正标记单元格后重试。`);
              return;
            }
          }
        }
      }
      // 新增草稿=追加(无 pk);解锁改过的历史行=覆盖更新(带主键)
      const payload = [
        ...filledDrafts.map((r) => ({ data: buildData(r) })),
        ...editedHistory.map((r) => ({ data: buildData(r), pk: pkVisible.map((f) => String(r[f.field_key] ?? '')).join('|') })),
      ];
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
        <Space>
          <Space.Compact>
            <Button icon={<PlusOutlined />} onClick={() => addRows(1)}>新增一行</Button>
            <Dropdown menu={{ items: [{ key: '5', label: '新增 5 行' }, { key: '10', label: '新增 10 行' }], onClick: ({ key }) => addRows(Number(key)) }}>
              <Button icon={<DownOutlined />} />
            </Dropdown>
          </Space.Compact>
          {multiRow && (
            <Tooltip title="把现有台账数据复制为新草稿,改动后提交(适合周期重复填报「带出上期值」)">
              <Button icon={<CopyOutlined />} onClick={copyLastPeriod}>复制上期</Button>
            </Tooltip>
          )}
          {multiRow && (
            <Upload accept=".xlsx,.xls,.docx,.pdf,.csv" showUploadList={false} beforeUpload={(file) => handleImportFile(file as unknown as File)}>
              <Tooltip title="上传 Word/PDF/Excel/CSV,自动解析抽表 + 按列名匹配字段,填入草稿(智能导入)">
                <Button icon={<UploadOutlined />} loading={importing}>上传文件</Button>
              </Tooltip>
            </Upload>
          )}
          {aiSmartFill && multiRow && (
            <Tooltip title="对已填的几行推断规律(递增/日期/众数/关联),自动补其余空白行;AI 仅建议,提交前可改">
              <Button icon={<ThunderboltOutlined />} loading={aiFilling} onClick={runAiFill}>AI 智能填报</Button>
            </Tooltip>
          )}
          {aiPredict && multiRow && (
            <Tooltip title="按台账历史趋势预测下一期一行数据(需联网/本地模型);AI 仅建议,提交前可改">
              <Button icon={<ExperimentOutlined />} loading={predicting} onClick={runAiPredict}>AI 预测下期</Button>
            </Tooltip>
          )}
          {aiValidate && (
            <Tooltip title={`对待提交行做离群/格式/重复/跨字段检查(以历史台账为基线);${blockMode ? '当前为「阻断提交」,有疑似问题将无法提交' : '仅提示不阻断'}`}>
              <Button icon={<SafetyCertificateOutlined />} loading={validating} onClick={runAiValidate}>AI 校验</Button>
            </Tooltip>
          )}
        </Space>
        <Space size={12}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>现有 {historyCount} 条</Typography.Text>
          {newCount > 0 && <Tag color="blue">新增 {newCount}</Tag>}
          {editCount > 0 && <Tag color="orange">修改 {editCount}</Tag>}
        </Space>
      </Space>

      {aiWarnings.length > 0 && (
        <Alert
          type={aiWarnings.some((w) => w.severity === 'error') ? 'error' : 'warning'}
          showIcon
          closable
          onClose={() => { setAiWarnings([]); setWarnCells(new Map()); }}
          title={`AI 校验发现 ${aiWarnings.length} 处疑似问题(已在单元格标记${blockMode ? ';「阻断提交」已开启,修正前无法提交' : ',仅提示不阻断提交'})`}
          description={
            <div style={{ maxHeight: 132, overflow: 'auto', fontSize: 12 }}>
              {aiWarnings.slice(0, 15).map((w, i) => (
                <div key={i}>
                  <Tag color={w.severity === 'error' ? 'red' : 'orange'} style={{ marginInlineEnd: 6 }}>第 {w.row + 1} 行</Tag>
                  <Typography.Text strong>{w.column}</Typography.Text>:{w.message}
                </div>
              ))}
              {aiWarnings.length > 15 && <div style={{ marginTop: 4, color: '#999' }}>…还有 {aiWarnings.length - 15} 条</div>}
            </div>
          }
        />
      )}

      <div className="fill-sheet">
        <Table rowKey="_id" dataSource={rows} columns={columns} pagination={false} size="small" bordered scroll={{ x: 'max-content' }} rowClassName={(r) => (r._locked ? 'ledger-locked' : '')} />
      </div>
    </Space>
  );
}
