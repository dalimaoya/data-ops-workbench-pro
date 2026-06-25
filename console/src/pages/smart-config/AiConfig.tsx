import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  App, Alert, Button, Card, Divider, Input, InputNumber, Radio, Segmented, Select,
  Skeleton, Space, Switch, Tag, Typography,
} from 'antd';
import { ApiOutlined, CloudOutlined, DesktopOutlined, RobotOutlined, ThunderboltOutlined, SafetyCertificateOutlined, ClearOutlined } from '@ant-design/icons';
import {
  fetchAiConfig, updateAiConfig, testAiConnection,
  fetchAiValidateConfig, updateAiValidateConfig, fetchAiCleaningRules, updateAiCleaningRules,
} from '../../api';
import type { AiConfig as AiConfigT, AiConfigUpdate, AiValidateConfig, AiCleaningRules } from '../../api/types';
import { ErrorBlock } from '../../components/ErrorBlock';
import { useAuth } from '../../context/AuthContext';


// 三引擎模式说明(对齐后端 engine_mode)。
const MODES: { value: AiConfigT['engine_mode']; label: string; icon: React.ReactNode; desc: string }[] = [
  { value: 'builtin', label: '离线规则', icon: <ThunderboltOutlined />, desc: '内置规则引擎,不依赖任何模型/外网。字段推断、批量规则填、统计校验均可离线运行。' },
  { value: 'cloud', label: '联网 API', icon: <CloudOutlined />, desc: '调用云端大模型 API(DeepSeek/通义/智谱/OpenAI/Claude 等),规则无果时由模型兜底。需外网。' },
  { value: 'local', label: '本地模型', icon: <DesktopOutlined />, desc: '调用内网部署的本地模型(Ollama/vLLM 等 OpenAI 兼容端点),数据不出内网。' },
];

// 云平台预设:选中自动填 URL/协议/模型,省去手填(政企管理员不必记各家地址)。
const CLOUD_PRESETS: { name: string; protocol: string; url: string; model: string }[] = [
  { name: 'DeepSeek', protocol: 'openai', url: 'https://api.deepseek.com/v1/chat/completions', model: 'deepseek-chat' },
  { name: '通义千问', protocol: 'openai', url: 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions', model: 'qwen-plus' },
  { name: '智谱 GLM', protocol: 'openai', url: 'https://open.bigmodel.cn/api/paas/v4/chat/completions', model: 'glm-4-plus' },
  { name: '硅基流动', protocol: 'openai', url: 'https://api.siliconflow.cn/v1/chat/completions', model: 'deepseek-ai/DeepSeek-V3' },
  { name: 'Kimi', protocol: 'openai', url: 'https://api.moonshot.cn/v1/chat/completions', model: 'moonshot-v1-8k' },
  { name: 'OpenAI', protocol: 'openai', url: 'https://api.openai.com/v1/chat/completions', model: 'gpt-4o' },
  { name: 'Claude', protocol: 'claude', url: 'https://api.anthropic.com/v1/messages', model: 'claude-sonnet-4-6' },
];

// feature_flags 友好名(后端键 → 中文)。
const FLAG_LABELS: Record<string, string> = {
  field_suggest: '字段建议(命名 / 枚举)',
  data_validate: '智能校验(离群 / 格式 / 跨字段)',
  batch_fill: '批量智能填报',
  nl_query: '自然语言查询',
  log_analyze: '日志分析',
  impact_assess: '影响评估',
  health_check: '健康巡检',
};
// 与填报平台 pivot 对齐:这三项是 DBA/运维向能力,本平台暂未接入界面(预留开关,默认不展示在业务页面)。
const OPS_FLAGS = new Set(['nl_query', 'log_analyze', 'impact_assess', 'health_check']);

const PROTOCOLS = [
  { value: 'openai', label: 'OpenAI 兼容 (/chat/completions)' },
  { value: 'claude', label: 'Claude (/messages)' },
];

const OUTLIER_RANGES = [
  { value: 'p1_p99', label: '宽松(P1–P99)' },
  { value: 'p5_p95', label: '标准(P5–P95)' },
  { value: 'p10_p90', label: '严格(P10–P90)' },
];

const CLEANING_LABELS: { key: keyof AiCleaningRules; label: string }[] = [
  { key: 'fullwidth_to_halfwidth', label: '全角转半角' },
  { key: 'trim_whitespace', label: '去除首尾空格' },
  { key: 'normalize_linebreaks', label: '规范化换行符' },
  { key: 'null_standardization', label: '空值标准化(NULL / 空 / — 统一)' },
  { key: 'format_conversion', label: '格式自动转换' },
  { key: 'thousands_separator', label: '去除千分位分隔符' },
];

export default function AiConfig() {
  const { message } = App.useApp();
  const { user } = useAuth();
  const canEdit = user?.role === 'admin' || user?.role === 'superadmin';
  const [cfg, setCfg] = useState<AiConfigT | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<'cloud' | 'local' | null>(null);
  // 新输入的密钥(留空=不变;已配置时输入框只作覆盖用)。
  const [cloudKey, setCloudKey] = useState('');
  const [localKey, setLocalKey] = useState('');
  // 智能校验配置 + 导入清洗规则(独立后端端点,随页一起读写)。
  const [vc, setVc] = useState<AiValidateConfig | null>(null);
  const [cr, setCr] = useState<AiCleaningRules | null>(null);

  const load = () => {
    setCfg(null);
    setErr(null);
    fetchAiConfig().then(setCfg).catch((e) => setErr(errText(e)));
    fetchAiValidateConfig().then(setVc).catch(() => undefined);
    fetchAiCleaningRules().then(setCr).catch(() => undefined);
  };
  useEffect(load, []);

  const set = <K extends keyof AiConfigT>(k: K, v: AiConfigT[K]) =>
    setCfg((p) => (p ? { ...p, [k]: v } : p));
  const setFlag = (key: string, v: boolean) =>
    setCfg((p) => (p ? { ...p, feature_flags: { ...p.feature_flags, [key]: v } } : p));

  const applyPreset = (name: string) => {
    const p = CLOUD_PRESETS.find((x) => x.name === name);
    if (!p) return;
    setCfg((c) => (c ? { ...c, cloud_platform_name: p.name, cloud_api_protocol: p.protocol, cloud_api_url: p.url, cloud_model_name: p.model } : c));
  };

  const save = async () => {
    if (!cfg) return;
    setSaving(true);
    try {
      const body: AiConfigUpdate = {
        ai_enabled: cfg.ai_enabled,
        engine_mode: cfg.engine_mode,
        cloud_platform_name: cfg.cloud_platform_name,
        cloud_api_protocol: cfg.cloud_api_protocol,
        cloud_api_url: cfg.cloud_api_url,
        cloud_model_name: cfg.cloud_model_name,
        cloud_max_tokens: cfg.cloud_max_tokens,
        cloud_temperature: cfg.cloud_temperature,
        local_api_protocol: cfg.local_api_protocol,
        local_api_url: cfg.local_api_url,
        local_model_name: cfg.local_model_name,
        local_max_tokens: cfg.local_max_tokens,
        local_temperature: cfg.local_temperature,
        feature_flags: cfg.feature_flags,
      };
      // 仅在用户输入了新密钥时才提交(否则后端会保留原值)。
      if (cloudKey.trim()) body.cloud_api_key = cloudKey.trim();
      if (localKey.trim()) body.local_api_key = localKey.trim();
      const updated = await updateAiConfig(body);
      setCfg(updated);
      if (vc) setVc(await updateAiValidateConfig(vc));
      if (cr) setCr(await updateAiCleaningRules(cr));
      setCloudKey('');
      setLocalKey('');
      message.success('AI 配置已保存');
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const test = async (mode: 'cloud' | 'local') => {
    if (!cfg) return;
    setTesting(mode);
    try {
      const res = await testAiConnection({
        test_mode: mode,
        api_protocol: mode === 'cloud' ? cfg.cloud_api_protocol : cfg.local_api_protocol,
        api_url: mode === 'cloud' ? cfg.cloud_api_url : cfg.local_api_url,
        api_key: (mode === 'cloud' ? cloudKey : localKey).trim() || undefined,
        model_name: mode === 'cloud' ? cfg.cloud_model_name : cfg.local_model_name,
        max_tokens: mode === 'cloud' ? cfg.cloud_max_tokens : cfg.local_max_tokens,
        temperature: mode === 'cloud' ? cfg.cloud_temperature : cfg.local_temperature,
      });
      if (res.ok) message.success(res.message || '连接成功');
      else message.error(res.message || '连接失败');
    } catch (e) {
      message.error(errText(e));
    } finally {
      setTesting(null);
    }
  };

  const flagKeys = useMemo(() => Object.keys(cfg?.feature_flags ?? {}), [cfg]);
  const fillingFlags = flagKeys.filter((k) => !OPS_FLAGS.has(k));
  const opsFlags = flagKeys.filter((k) => OPS_FLAGS.has(k));

  if (err && !cfg) return <Card><ErrorBlock error={err} onRetry={load} variant="card" /></Card>;
  if (!cfg) return <Card><Skeleton active /></Card>;

  const ro = !canEdit; // 只读(非管理员)
  const keyPlaceholder = (set: boolean) => (set ? '已配置(留空则不修改)' : '请输入 API Key');
  // 卡片标题徽标:该模式是否为当前生效模式。
  const modeBadge = (m: AiConfigT['engine_mode']) =>
    cfg.engine_mode === m
      ? <Tag color="green" style={{ marginInlineEnd: 0 }}>生效中</Tag>
      : <Tag style={{ marginInlineEnd: 0 }}>未启用</Tag>;

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {ro && (
        <Alert
          type="warning"
          showIcon
          title="只读模式"
          description="AI 配置仅管理员可修改,当前账号为只读。"
        />
      )}

      {/* 引擎模式 + 总开关 */}
      <Card
        title={<Space><RobotOutlined /><span>AI 引擎</span></Space>}
        extra={
          <Space size={8}>
            <Typography.Text type="secondary" style={{ fontSize: 13 }}>AI 总开关</Typography.Text>
            <Switch checked={cfg.ai_enabled} disabled={ro} onChange={(v) => set('ai_enabled', v)} />
          </Space>
        }
      >
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          选择 AI 能力的运行模式。三种模式的配置相互独立、随时切换;离线规则始终可用,联网/本地按需启用。
        </Typography.Text>
        <Radio.Group
          value={cfg.engine_mode}
          onChange={(e) => set('engine_mode', e.target.value)}
          style={{ display: 'block', marginTop: 16 }}
          disabled={ro || !cfg.ai_enabled}
        >
          <Space orientation="vertical" size={10} style={{ width: '100%' }}>
            {MODES.map((m) => (
              <Radio key={m.value} value={m.value} style={{ width: '100%' }}>
                <Space size={6}>
                  {m.icon}
                  <Typography.Text strong>{m.label}</Typography.Text>
                  {cfg.engine_mode === m.value && <Tag color="blue">当前</Tag>}
                </Space>
                <div style={{ color: 'rgba(0,0,0,0.45)', fontSize: 12, marginTop: 2 }}>{m.desc}</div>
              </Radio>
            ))}
          </Space>
        </Radio.Group>
      </Card>

      {/* 离线规则 */}
      <Card size="small" title={<Space><ThunderboltOutlined /><span>离线规则引擎</span>{modeBadge('builtin')}</Space>}>
        <Alert
          type="success"
          showIcon
          title="内置规则引擎始终可用,无需配置"
          description="数字/日期递增推断、众数补值、关联列推断、正则批量规则填、离群/格式/重复/跨字段统计校验、字段中文名与枚举建议——这些能力均不依赖外部模型,可在完全离线环境运行。仅当规则无果时,联网/本地模式才会调用大模型兜底。"
        />
      </Card>

      {/* 联网 API */}
      <Card title={<Space><CloudOutlined /><span>联网 API(云端大模型)</span>{modeBadge('cloud')}</Space>}>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Field label="快速预设">
            <Select
              style={{ width: '100%' }}
              placeholder="选择常见平台,自动填入地址/协议/模型"
              disabled={ro}
              value={undefined}
              onChange={applyPreset}
              options={CLOUD_PRESETS.map((p) => ({ value: p.name, label: p.name }))}
            />
          </Field>
          <Field label="平台名称">
            <Input
              placeholder="如 DeepSeek / 通义千问 / 智谱 / OpenAI"
              value={cfg.cloud_platform_name}
              disabled={ro}
              onChange={(e) => set('cloud_platform_name', e.target.value)}
              allowClear
            />
          </Field>
          <Field label="接口协议">
            <Select
              style={{ width: '100%' }}
              value={cfg.cloud_api_protocol || 'openai'}
              disabled={ro}
              onChange={(v) => set('cloud_api_protocol', v)}
              options={PROTOCOLS}
            />
          </Field>
          <Field label="API 地址">
            <Input
              placeholder="https://api.deepseek.com/v1/chat/completions"
              value={cfg.cloud_api_url}
              disabled={ro}
              onChange={(e) => set('cloud_api_url', e.target.value)}
              allowClear
            />
          </Field>
          <Field label="API Key">
            <Input.Password
              placeholder={keyPlaceholder(cfg.cloud_api_key_set)}
              value={cloudKey}
              disabled={ro}
              onChange={(e) => setCloudKey(e.target.value)}
            />
          </Field>
          <Field label="模型名称">
            <Input
              placeholder="如 deepseek-chat"
              value={cfg.cloud_model_name}
              disabled={ro}
              onChange={(e) => set('cloud_model_name', e.target.value)}
              allowClear
            />
          </Field>
          <Field label="max_tokens / temperature">
            <Space>
              <InputNumber min={1} max={32768} value={cfg.cloud_max_tokens} disabled={ro} onChange={(v) => set('cloud_max_tokens', v ?? 4096)} />
              <InputNumber min={0} max={2} step={0.1} value={cfg.cloud_temperature} disabled={ro} onChange={(v) => set('cloud_temperature', v ?? 0.3)} />
            </Space>
          </Field>
          <Divider style={{ margin: '4px 0' }} />
          <Button icon={<ApiOutlined />} loading={testing === 'cloud'} disabled={ro} onClick={() => test('cloud')}>测试连接</Button>
        </Space>
      </Card>

      {/* 本地模型 */}
      <Card title={<Space><DesktopOutlined /><span>本地模型(内网部署)</span>{modeBadge('local')}</Space>}>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Field label="接口协议">
            <Select
              style={{ width: '100%' }}
              value={cfg.local_api_protocol || 'openai'}
              disabled={ro}
              onChange={(v) => set('local_api_protocol', v)}
              options={PROTOCOLS}
            />
          </Field>
          <Field label="API 地址">
            <Input
              placeholder="http://127.0.0.1:11434/v1/chat/completions"
              value={cfg.local_api_url}
              disabled={ro}
              onChange={(e) => set('local_api_url', e.target.value)}
              allowClear
            />
          </Field>
          <Field label="API Key(可选)">
            <Input.Password
              placeholder={keyPlaceholder(cfg.local_api_key_set)}
              value={localKey}
              disabled={ro}
              onChange={(e) => setLocalKey(e.target.value)}
            />
          </Field>
          <Field label="模型名称">
            <Input
              placeholder="如 qwen2.5:7b"
              value={cfg.local_model_name}
              disabled={ro}
              onChange={(e) => set('local_model_name', e.target.value)}
              allowClear
            />
          </Field>
          <Field label="max_tokens / temperature">
            <Space>
              <InputNumber min={1} max={32768} value={cfg.local_max_tokens} disabled={ro} onChange={(v) => set('local_max_tokens', v ?? 4096)} />
              <InputNumber min={0} max={2} step={0.1} value={cfg.local_temperature} disabled={ro} onChange={(v) => set('local_temperature', v ?? 0.3)} />
            </Space>
          </Field>
          <Divider style={{ margin: '4px 0' }} />
          <Button icon={<ApiOutlined />} loading={testing === 'local'} disabled={ro} onClick={() => test('local')}>测试连接</Button>
        </Space>
      </Card>

      {/* 功能开关 */}
      <Card title="功能开关">
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          逐项启停 AI 能力点;关闭后对应入口在业务页面隐藏。离线规则模式下,未联网的能力仍以规则路径运行。
        </Typography.Text>

        <Typography.Text strong style={{ display: 'block', marginTop: 14, marginBottom: 4, fontSize: 13 }}>填报相关</Typography.Text>
        {fillingFlags.map((k, i) => (
          <FlagRow key={k} label={FLAG_LABELS[k] ?? k} checked={!!cfg.feature_flags[k]} disabled={ro || !cfg.ai_enabled} first={i === 0} onChange={(v) => setFlag(k, v)} />
        ))}

        {opsFlags.length > 0 && (
          <>
            <Typography.Text strong style={{ display: 'block', marginTop: 16, fontSize: 13 }}>
              运维 / 查询 <Tag style={{ marginLeft: 6 }}>预留</Tag>
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>这些能力面向 DBA/运维,本填报平台暂未接入界面,开关仅作预留。</Typography.Text>
            <div style={{ marginTop: 4 }}>
              {opsFlags.map((k, i) => (
                <FlagRow key={k} label={FLAG_LABELS[k] ?? k} checked={!!cfg.feature_flags[k]} disabled={ro || !cfg.ai_enabled} first={i === 0} onChange={(v) => setFlag(k, v)} />
              ))}
            </div>
          </>
        )}
      </Card>

      {/* 智能校验 / 导入清洗 */}
      {vc && cr && (
        <Card title={<Space><SafetyCertificateOutlined /><span>智能校验 / 导入清洗</span></Space>}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            智能校验用于填报「提交前质量门」(离群/格式/重复/跨字段);导入清洗用于导入链路的自动规整。
          </Typography.Text>

          <Typography.Text strong style={{ display: 'block', marginTop: 14, marginBottom: 8, fontSize: 13 }}>智能校验</Typography.Text>
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Field label="离群范围">
              <Select style={{ width: '100%' }} disabled={ro} value={vc.outlier_range} onChange={(v) => setVc({ ...vc, outlier_range: v })} options={OUTLIER_RANGES} />
            </Field>
            <Field label="历史样本量">
              <InputNumber style={{ width: '100%' }} min={50} max={100000} disabled={ro} value={vc.history_sample_size} onChange={(v) => setVc({ ...vc, history_sample_size: v ?? 1000 })} />
            </Field>
            <Field label="告警行为">
              <Segmented
                disabled={ro}
                value={vc.warning_behavior}
                onChange={(v) => setVc({ ...vc, warning_behavior: v as string })}
                options={[{ label: '仅提示', value: 'warn' }, { label: '阻断提交', value: 'block' }]}
              />
            </Field>
            <Field label="跳过字段">
              <Select mode="tags" style={{ width: '100%' }} disabled={ro} placeholder="输入字段标识回车添加" value={vc.skip_fields} onChange={(v) => setVc({ ...vc, skip_fields: v as string[] })} />
            </Field>
          </Space>

          <Divider style={{ margin: '16px 0 4px' }} />
          <Typography.Text strong style={{ fontSize: 13 }}><Space size={6}><ClearOutlined />导入清洗规则</Space></Typography.Text>
          <div style={{ marginTop: 6 }}>
            {CLEANING_LABELS.map((c, i) => (
              <FlagRow key={c.key} label={c.label} checked={!!cr[c.key]} disabled={ro} first={i === 0} onChange={(v) => setCr({ ...cr, [c.key]: v })} />
            ))}
          </div>
        </Card>
      )}

      {!ro && (
        <div style={{ position: 'sticky', bottom: 0, padding: '12px 0', textAlign: 'right' }}>
          <Space>
            <Button onClick={load}>重置</Button>
            <Button type="primary" loading={saving} onClick={save}>保存配置</Button>
          </Space>
        </div>
      )}
    </Space>
  );
}

// 标签 + 控件的两列行(标签固定宽,控件自适应)。
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <div style={{ width: 160, flexShrink: 0, color: 'rgba(0,0,0,0.65)', fontSize: 13 }}>{label}</div>
      <div style={{ flex: 1, minWidth: 0 }}>{children}</div>
    </div>
  );
}

// 功能开关单行。
function FlagRow({ label, checked, disabled, first, onChange }: { label: string; checked: boolean; disabled: boolean; first: boolean; onChange: (v: boolean) => void }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 0', borderTop: first ? undefined : '1px solid #f0f0f0' }}>
      <Typography.Text>{label}</Typography.Text>
      <Switch checked={checked} disabled={disabled} onChange={onChange} />
    </div>
  );
}
