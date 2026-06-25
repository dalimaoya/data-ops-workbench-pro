import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  App, Button, Card, Checkbox, Input, InputNumber, Modal, Popconfirm, Select, Skeleton,
  Space, Switch, Table, Tabs, Tag, Typography,
} from 'antd';
import { PlusOutlined, EditOutlined, DeleteOutlined, ApiOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import {
  fetchNotifyChannels, createNotifyChannel, updateNotifyChannel, deleteNotifyChannel, testNotifyChannel,
  fetchNotifySubscriptions, saveNotifySubscriptions, fetchNotifyLogs,
} from '../../api';
import type { NotifyChannel, NotifyLogItem } from '../../api/types';
import { ErrorBlock } from '../../components/ErrorBlock';
import { useAuth } from '../../context/AuthContext';


type Field = { key: string; label: string; sensitive?: boolean; type?: 'text' | 'number' | 'switch' };
const CHANNEL_META: Record<string, { label: string; fields: Field[] }> = {
  wechat_bot: { label: '企业微信机器人', fields: [{ key: 'webhook_url', label: 'Webhook 地址', sensitive: true }] },
  dingtalk_bot: { label: '钉钉机器人', fields: [{ key: 'webhook_url', label: 'Webhook 地址', sensitive: true }] },
  webhook: { label: '自定义 Webhook', fields: [{ key: 'url', label: 'Webhook 地址', sensitive: true }, { key: 'secret', label: '签名密钥(可选)', sensitive: true }] },
  email: { label: '邮件 (SMTP)', fields: [
    { key: 'smtp_host', label: 'SMTP 主机' },
    { key: 'smtp_port', label: '端口', type: 'number' },
    { key: 'smtp_username', label: '用户名' },
    { key: 'smtp_password', label: '密码', sensitive: true },
    { key: 'smtp_from_email', label: '发件人邮箱' },
    { key: 'smtp_to_emails', label: '收件人(逗号分隔)' },
    { key: 'smtp_use_ssl', label: '使用 SSL', type: 'switch' },
  ] },
};
const CHANNEL_LABEL = (t: string) => CHANNEL_META[t]?.label ?? t;
const EVENT_LABEL: Record<string, string> = {
  writeback: '回写完成', export: '导出完成', import: '导入完成', approval: '审批事件',
  user_change: '用户变更', health_alert: '健康告警', platform_backup: '平台备份',
  task_fail: '任务失败', form_fill_reminder: '填报催办',
};
const fmtTime = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '—');

export default function NotificationPush() {
  const { message } = App.useApp();
  const { user } = useAuth();
  const canEdit = ['admin', 'superadmin'].includes(user?.role ?? '');

  return (
    <Card>
      <Tabs
        items={[
          { key: 'channels', label: '推送渠道', children: <ChannelsTab canEdit={canEdit} message={message} /> },
          { key: 'subs', label: '事件订阅', children: <SubsTab canEdit={canEdit} message={message} /> },
          { key: 'logs', label: '推送日志', children: <LogsTab message={message} /> },
        ]}
      />
    </Card>
  );
}

// ── 渠道 ──
function ChannelsTab({ canEdit, message }: { canEdit: boolean; message: any }) {
  const [items, setItems] = useState<NotifyChannel[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState<NotifyChannel | 'new' | null>(null);
  const [draft, setDraft] = useState<{ channel_type: string; name: string; enabled: boolean; cfg: Record<string, any> }>({ channel_type: 'wechat_bot', name: '', enabled: true, cfg: {} });
  const [testing, setTesting] = useState<number | null>(null);

  const load = () => { setItems(null); setErr(null); fetchNotifyChannels().then(setItems).catch((e) => setErr(errText(e))); };
  useEffect(load, []);

  const openNew = () => { setDraft({ channel_type: 'wechat_bot', name: '', enabled: true, cfg: {} }); setEditing('new'); };
  const openEdit = (ch: NotifyChannel) => { setDraft({ channel_type: ch.channel_type, name: ch.name, enabled: ch.enabled, cfg: { ...ch.config } }); setEditing(ch); };

  const submit = async () => {
    if (!draft.name.trim()) { message.warning('请输入渠道名称'); return; }
    // 组装 config:敏感字段留空则不提交(后端保留原值);非敏感按值;端口转数字;ssl 转布尔。
    const meta = CHANNEL_META[draft.channel_type];
    const config: Record<string, any> = {};
    meta.fields.forEach((f) => {
      const v = draft.cfg[f.key];
      if (f.sensitive) { if (v) config[f.key] = v; return; }
      if (f.type === 'switch') config[f.key] = !!v;
      else if (f.type === 'number') { if (v !== undefined && v !== '') config[f.key] = Number(v); }
      else if (v !== undefined && v !== '') config[f.key] = v;
    });
    try {
      if (editing === 'new') await createNotifyChannel({ channel_type: draft.channel_type, name: draft.name, config, enabled: draft.enabled });
      else if (editing) await updateNotifyChannel(editing.id, { name: draft.name, config, enabled: draft.enabled });
      message.success('已保存'); setEditing(null); load();
    } catch (e) { message.error(errText(e)); }
  };

  const remove = async (ch: NotifyChannel) => { try { await deleteNotifyChannel(ch.id); message.success('已删除'); load(); } catch (e) { message.error(errText(e)); } };
  const test = async (ch: NotifyChannel) => {
    setTesting(ch.id);
    try { const r = await testNotifyChannel(ch.id); r.success ? message.success('测试发送成功') : message.error(`测试失败:${r.detail || ''}`); }
    catch (e) { message.error(errText(e)); } finally { setTesting(null); }
  };

  const columns: ColumnsType<NotifyChannel> = [
    { title: '名称', dataIndex: 'name' },
    { title: '类型', dataIndex: 'channel_type', width: 160, render: (v) => <Tag color="blue">{CHANNEL_LABEL(v)}</Tag> },
    { title: '状态', dataIndex: 'enabled', width: 90, render: (v) => (v ? <Tag color="green">已启用</Tag> : <Tag>已停用</Tag>) },
    { title: '创建人', dataIndex: 'created_by', width: 110 },
    {
      title: '操作', key: 'op', width: 200, fixed: 'right',
      render: (_v, ch) => (
        <Space size={0}>
          <Button size="small" type="link" icon={<ApiOutlined />} loading={testing === ch.id} onClick={() => test(ch)}>测试</Button>
          <Button size="small" type="link" icon={<EditOutlined />} disabled={!canEdit} onClick={() => openEdit(ch)}>编辑</Button>
          <Popconfirm title="删除该渠道?" disabled={!canEdit} onConfirm={() => remove(ch)}>
            <Button size="small" type="link" danger icon={<DeleteOutlined />} disabled={!canEdit}>删除</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  if (err && !items) return <ErrorBlock error={err} onRetry={load} />;

  const meta = CHANNEL_META[draft.channel_type];
  return (
    <>
      <Space style={{ marginBottom: 12, justifyContent: 'space-between', width: '100%' }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>配置企微/钉钉/邮件/Webhook 渠道;敏感字段(地址/密钥/密码)回显为「已配置」,留空则不修改。</Typography.Text>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
          <Button type="primary" icon={<PlusOutlined />} disabled={!canEdit} onClick={openNew}>新增渠道</Button>
        </Space>
      </Space>
      <Table rowKey="id" size="small" loading={!items} columns={columns} dataSource={items ?? []} pagination={false} scroll={{ x: 'max-content' }} />

      <Modal title={editing === 'new' ? '新增渠道' : '编辑渠道'} open={!!editing} onCancel={() => setEditing(null)} onOk={submit} okText="保存" destroyOnHidden>
        <Space orientation="vertical" size={12} style={{ width: '100%', marginTop: 12 }}>
          <Field label="渠道类型">
            <Select
              style={{ width: '100%' }} value={draft.channel_type}
              disabled={editing !== 'new'}
              onChange={(v) => setDraft((d) => ({ ...d, channel_type: v, cfg: {} }))}
              options={Object.keys(CHANNEL_META).map((k) => ({ value: k, label: CHANNEL_META[k].label }))}
            />
          </Field>
          <Field label="渠道名称">
            <Input value={draft.name} onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} placeholder="如 运维群企微机器人" />
          </Field>
          {meta.fields.map((f) => {
            const configured = !!draft.cfg[`${f.key}_configured`];
            return (
              <Field key={f.key} label={f.label}>
                {f.type === 'switch' ? (
                  <Switch checked={!!draft.cfg[f.key]} onChange={(v) => setDraft((d) => ({ ...d, cfg: { ...d.cfg, [f.key]: v } }))} />
                ) : f.sensitive ? (
                  <Input.Password
                    placeholder={configured ? '已配置(留空不改)' : '请输入'}
                    value={draft.cfg[f.key] && typeof draft.cfg[f.key] === 'string' && !draft.cfg[f.key].startsWith('__') ? draft.cfg[f.key] : undefined}
                    onChange={(e) => setDraft((d) => ({ ...d, cfg: { ...d.cfg, [f.key]: e.target.value } }))}
                  />
                ) : f.type === 'number' ? (
                  <InputNumber style={{ width: '100%' }} value={draft.cfg[f.key]} onChange={(v) => setDraft((d) => ({ ...d, cfg: { ...d.cfg, [f.key]: v } }))} />
                ) : (
                  <Input value={draft.cfg[f.key] ?? ''} onChange={(e) => setDraft((d) => ({ ...d, cfg: { ...d.cfg, [f.key]: e.target.value } }))} />
                )}
              </Field>
            );
          })}
          <Field label="启用"><Switch checked={draft.enabled} onChange={(v) => setDraft((d) => ({ ...d, enabled: v }))} /></Field>
        </Space>
      </Modal>
    </>
  );
}

// ── 订阅矩阵 ──
function SubsTab({ canEdit, message }: { canEdit: boolean; message: any }) {
  const [channels, setChannels] = useState<NotifyChannel[] | null>(null);
  const [eventTypes, setEventTypes] = useState<string[]>([]);
  const [matrix, setMatrix] = useState<Record<string, Set<string>>>({});
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = () => {
    setErr(null); setChannels(null);
    Promise.all([fetchNotifyChannels(), fetchNotifySubscriptions()])
      .then(([chs, sub]) => {
        setChannels(chs);
        setEventTypes(sub.event_types);
        const m: Record<string, Set<string>> = {};
        Object.entries(sub.subscriptions).forEach(([cid, evts]) => { m[cid] = new Set(evts); });
        setMatrix(m);
      })
      .catch((e) => setErr(errText(e)));
  };
  useEffect(load, []);

  const toggle = (cid: number, evt: string, on: boolean) => setMatrix((prev) => {
    const next = { ...prev }; const s = new Set(next[String(cid)] ?? []);
    on ? s.add(evt) : s.delete(evt); next[String(cid)] = s; return next;
  });
  const save = async () => {
    setSaving(true);
    try {
      const payload: Record<string, string[]> = {};
      Object.entries(matrix).forEach(([cid, s]) => { if (s.size) payload[cid] = [...s]; });
      await saveNotifySubscriptions(payload); message.success('订阅已保存');
    } catch (e) { message.error(errText(e)); } finally { setSaving(false); }
  };

  if (err && !channels) return <ErrorBlock error={err} onRetry={load} />;
  if (!channels) return <Skeleton active />;
  if (!channels.length) return <Typography.Text type="secondary">请先在「推送渠道」添加渠道,再配置订阅。</Typography.Text>;

  const columns: ColumnsType<NotifyChannel> = [
    { title: '渠道', dataIndex: 'name', fixed: 'left', width: 180, render: (v, ch) => <Space orientation="vertical" size={0}><Typography.Text strong>{v}</Typography.Text><Tag color="blue" style={{ marginInlineEnd: 0 }}>{CHANNEL_LABEL(ch.channel_type)}</Tag></Space> },
    ...eventTypes.map((evt) => ({
      title: EVENT_LABEL[evt] ?? evt, dataIndex: evt, width: 96, align: 'center' as const,
      render: (_v: unknown, ch: NotifyChannel) => (
        <Checkbox checked={matrix[String(ch.id)]?.has(evt) ?? false} disabled={!canEdit} onChange={(e) => toggle(ch.id, evt, e.target.checked)} />
      ),
    })),
  ];
  return (
    <>
      <Space style={{ marginBottom: 12, justifyContent: 'space-between', width: '100%' }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>勾选「渠道 × 事件」:某事件发生时,推送到所有订阅它的启用渠道。填报催办、审批等都在此订阅。</Typography.Text>
        <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={!canEdit} onClick={save}>保存订阅</Button>
      </Space>
      <Table rowKey="id" size="small" columns={columns} dataSource={channels} pagination={false} scroll={{ x: 'max-content' }} />
    </>
  );
}

// ── 推送日志 ──
function LogsTab({ message }: { message: any }) {
  const [items, setItems] = useState<NotifyLogItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => { setItems(null); setErr(null); fetchNotifyLogs(100).then(setItems).catch((e) => setErr(errText(e))); };
  useEffect(load, []);

  const columns: ColumnsType<NotifyLogItem> = [
    { title: '时间', dataIndex: 'sent_at', width: 168, render: fmtTime },
    { title: '渠道', dataIndex: 'channel_name', width: 160, render: (v, r) => v ?? `#${r.channel_id}` },
    { title: '类型', dataIndex: 'channel_type', width: 150, render: (v) => (v ? CHANNEL_LABEL(v) : '—') },
    { title: '事件', dataIndex: 'event_type', width: 120, render: (v) => EVENT_LABEL[v] ?? v },
    { title: '状态', dataIndex: 'status', width: 88, render: (v) => (v === 'success' ? <Tag color="green">成功</Tag> : <Tag color="red">失败</Tag>) },
    { title: '内容 / 错误', key: 'detail', ellipsis: true, render: (_v, r) => r.error_message || r.payload || '—' },
  ];
  if (err && !items) return <ErrorBlock error={err} onRetry={load} />;
  return (
    <>
      <Space style={{ marginBottom: 12, justifyContent: 'flex-end', width: '100%' }}>
        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
      </Space>
      <Table rowKey="id" size="small" loading={!items} columns={columns} dataSource={items ?? []} pagination={{ pageSize: 20, hideOnSinglePage: true }} scroll={{ x: 'max-content' }} />
    </>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <div style={{ width: 130, flexShrink: 0, color: 'rgba(0,0,0,0.65)', fontSize: 13 }}>{label}</div>
      <div style={{ flex: 1, minWidth: 0 }}>{children}</div>
    </div>
  );
}
