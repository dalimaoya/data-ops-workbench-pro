import { useState, useEffect } from 'react';
import {
  Card, Tabs, Table, Button, Modal, Form, Input, Select, Switch, Space, Tag,
  Checkbox, message, Popconfirm, Spin,
} from 'antd';
import { PlusOutlined, DeleteOutlined, SendOutlined, EditOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { api } from '../../api/request';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import {
  MULTI_ACTION_COLUMN_WIDTH,
  TIME_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
} from '../../utils/tableUi';

const CHANNEL_TYPE_OPTION_KEYS = [
  { labelKey: 'notificationPush.channelTypeWechatBot', value: 'wechat_bot' },
  { labelKey: 'notificationPush.channelTypeDingtalkBot', value: 'dingtalk_bot' },
  { labelKey: 'notificationPush.channelTypeEmail', value: 'email' },
  { labelKey: 'notificationPush.channelTypeWebhook', value: 'webhook' },
];

const CHANNEL_TYPE_LABEL_KEYS: Record<string, string> = {
  wechat_bot: 'notificationPush.channelLabelWechatBot',
  dingtalk_bot: 'notificationPush.channelLabelDingtalkBot',
  email: 'notificationPush.channelLabelEmail',
  webhook: 'notificationPush.channelLabelWebhook',
};

const CHANNEL_TYPE_COLORS: Record<string, string> = {
  wechat_bot: 'green',
  dingtalk_bot: 'blue',
  email: 'orange',
  webhook: 'purple',
};

const EVENT_LABEL_KEYS: Record<string, string> = {
  writeback: 'notificationPush.eventWriteback',
  export: 'notificationPush.eventExport',
  import: 'notificationPush.eventImport',
  approval: 'notificationPush.eventApproval',
  user_change: 'notificationPush.eventUserChange',
  health_alert: 'notificationPush.eventHealthAlert',
  platform_backup: 'notificationPush.eventPlatformBackup',
  task_fail: 'notificationPush.eventTaskFail',
};

interface ChannelItem {
  id: number;
  channel_type: string;
  name: string;
  config: Record<string, any>;
  enabled: boolean;
  created_at: string | null;
}

interface LogItem {
  id: number;
  channel_id: number;
  channel_name: string;
  channel_type: string;
  event_type: string;
  payload: string | null;
  status: string;
  error_message: string | null;
  sent_at: string | null;
}

export default function NotificationPushPage() {
  const { t } = useTranslation();
  const [activeTab, setActiveTab] = useState('channels');

  // Channels
  const [channels, setChannels] = useState<ChannelItem[]>([]);
  const [channelLoading, setChannelLoading] = useState(false);
  const [channelModalOpen, setChannelModalOpen] = useState(false);
  const [editingChannelId, setEditingChannelId] = useState<number | null>(null);
  const [channelForm] = Form.useForm();
  const [channelType, setChannelType] = useState('wechat_bot');

  // Subscriptions
  const [eventTypes, setEventTypes] = useState<string[]>([]);
  const [subscriptions, setSubscriptions] = useState<Record<number, string[]>>({});
  const [subLoading, setSubLoading] = useState(false);
  const [subSaving, setSubSaving] = useState(false);

  // Logs
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [logLoading, setLogLoading] = useState(false);

  // ── Channels ──
  const fetchChannels = async () => {
    setChannelLoading(true);
    try {
      const res = await api.get('/notification-push/channels');
      setChannels(res.data.items || []);
    } catch { /* ignore */ } finally {
      setChannelLoading(false);
    }
  };

  const handleSaveChannel = async () => {
    const values = await channelForm.validateFields();
    const config: Record<string, any> = {};
    if (values.channel_type === 'wechat_bot' || values.channel_type === 'dingtalk_bot') {
      if (values.webhook_url) config.webhook_url = values.webhook_url;
    } else if (values.channel_type === 'email') {
      config.smtp_host = values.smtp_host;
      config.smtp_port = values.smtp_port || 465;
      config.smtp_username = values.smtp_username;
      if (values.smtp_password) config.smtp_password = values.smtp_password;
      config.smtp_from_email = values.smtp_from_email;
      config.smtp_to_emails = values.smtp_to_emails;
      config.smtp_use_ssl = values.smtp_use_ssl ?? true;
    } else if (values.channel_type === 'webhook') {
      if (values.webhook_url) config.url = values.webhook_url;
      if (values.webhook_secret) config.secret = values.webhook_secret;
    }
    try {
      if (editingChannelId) {
        await api.put(`/notification-push/channels/${editingChannelId}`, {
          name: values.name, config, enabled: values.enabled ?? true,
        });
      } else {
        await api.post('/notification-push/channels', {
          channel_type: values.channel_type, name: values.name, config, enabled: values.enabled ?? true,
        });
      }
      message.success(editingChannelId ? t('notificationPush.channelUpdated') : t('notificationPush.channelAdded'));
      setChannelModalOpen(false);
      channelForm.resetFields();
      setEditingChannelId(null);
      fetchChannels();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('notificationPush.operationFailed'));
    }
  };

  const handleDeleteChannel = async (id: number) => {
    try {
      await api.delete(`/notification-push/channels/${id}`);
      message.success(t('notificationPush.channelDeleted'));
      fetchChannels();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('notificationPush.deleteFailed'));
    }
  };

  const handleTestChannel = async (id: number) => {
    try {
      const res = await api.post(`/notification-push/channels/${id}/test`, { message: t('notificationPush.testMessageContent') });
      if (res.data.success) {
        message.success(t('notificationPush.testSentSuccess'));
      } else {
        message.warning(`${t('notificationPush.testFailed')}: ${res.data.detail || ''}`);
      }
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('notificationPush.testFailed'));
    }
  };

  const openEditChannel = (ch: ChannelItem) => {
    setEditingChannelId(ch.id);
    setChannelType(ch.channel_type);
    channelForm.resetFields();
    const cfg = ch.config || {};
    const formValues: any = {
      channel_type: ch.channel_type,
      name: ch.name,
      enabled: ch.enabled,
    };
    if (ch.channel_type === 'wechat_bot' || ch.channel_type === 'dingtalk_bot') {
      formValues.webhook_url = cfg.webhook_url;
    } else if (ch.channel_type === 'email') {
      formValues.smtp_host = cfg.smtp_host;
      formValues.smtp_port = cfg.smtp_port;
      formValues.smtp_username = cfg.smtp_username;
      formValues.smtp_from_email = cfg.smtp_from_email;
      formValues.smtp_to_emails = cfg.smtp_to_emails;
      formValues.smtp_use_ssl = cfg.smtp_use_ssl ?? true;
    } else if (ch.channel_type === 'webhook') {
      formValues.webhook_url = cfg.url;
    }
    channelForm.setFieldsValue(formValues);
    setChannelModalOpen(true);
  };

  const channelColumns = [
    {
      title: t('notificationPush.colChannelName'), dataIndex: 'name', key: 'name', width: 160,
    },
    {
      title: t('notificationPush.colType'), dataIndex: 'channel_type', key: 'channel_type', width: 120,
      render: (v: string) => <Tag color={CHANNEL_TYPE_COLORS[v]}>{CHANNEL_TYPE_LABEL_KEYS[v] ? t(CHANNEL_TYPE_LABEL_KEYS[v]) : v}</Tag>,
    },
    {
      title: t('notificationPush.colStatus'), dataIndex: 'enabled', key: 'enabled', width: 80,
      render: (v: boolean) => <Tag color={v ? 'green' : 'default'}>{v ? t('notificationPush.statusEnabled') : t('notificationPush.statusDisabled')}</Tag>,
    },
    {
      title: t('notificationPush.colCreatedAt'), dataIndex: 'created_at', key: 'created_at', width: TIME_COLUMN_WIDTH, render: renderTableTime,
    },
    {
      title: t('notificationPush.colAction'), key: 'action', width: MULTI_ACTION_COLUMN_WIDTH, fixed: 'right' as const,
      render: (_: unknown, record: ChannelItem) => (
        <Space size="small">
          <Button size="small" icon={<EditOutlined />} onClick={() => openEditChannel(record)}>{t('notificationPush.edit')}</Button>
          <Button size="small" icon={<SendOutlined />} onClick={() => handleTestChannel(record.id)}>{t('notificationPush.test')}</Button>
          <Popconfirm title={t('notificationPush.confirmDeleteChannel')} onConfirm={() => handleDeleteChannel(record.id)}>
            <Button size="small" danger icon={<DeleteOutlined />}>{t('notificationPush.delete')}</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  // ── Subscriptions ──
  const fetchSubscriptions = async () => {
    setSubLoading(true);
    try {
      const res = await api.get('/notification-push/subscriptions');
      setEventTypes(res.data.event_types || []);
      setSubscriptions(res.data.subscriptions || {});
      // Also refresh channels for the matrix display
      const chRes = await api.get('/notification-push/channels');
      setChannels(chRes.data.items || []);
    } catch { /* ignore */ } finally {
      setSubLoading(false);
    }
  };

  const handleToggleSub = (channelId: number, eventType: string, checked: boolean) => {
    setSubscriptions(prev => {
      const current = prev[channelId] || [];
      const next = checked
        ? [...current, eventType]
        : current.filter(e => e !== eventType);
      return { ...prev, [channelId]: next };
    });
  };

  const handleSaveSubscriptions = async () => {
    setSubSaving(true);
    try {
      await api.put('/notification-push/subscriptions', { subscriptions });
      message.success(t('notificationPush.subscriptionsSaved'));
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('notificationPush.saveFailed'));
    } finally {
      setSubSaving(false);
    }
  };

  // ── Logs ──
  const fetchLogs = async () => {
    setLogLoading(true);
    try {
      const res = await api.get('/notification-push/logs?limit=100');
      setLogs(res.data.items || []);
    } catch { /* ignore */ } finally {
      setLogLoading(false);
    }
  };

  const logColumns = [
    { title: 'ID', dataIndex: 'id', key: 'id', width: 60 },
    { title: t('notificationPush.colChannel'), dataIndex: 'channel_name', key: 'channel_name', width: 140 },
    {
      title: t('notificationPush.colType'), dataIndex: 'channel_type', key: 'channel_type', width: 100,
      render: (v: string) => <Tag color={CHANNEL_TYPE_COLORS[v]}>{CHANNEL_TYPE_LABEL_KEYS[v] ? t(CHANNEL_TYPE_LABEL_KEYS[v]) : v}</Tag>,
    },
    {
      title: t('notificationPush.colEvent'), dataIndex: 'event_type', key: 'event_type', width: 100,
      render: (v: string) => (EVENT_LABEL_KEYS[v] ? t(EVENT_LABEL_KEYS[v]) : v),
    },
    { title: t('notificationPush.colPayload'), dataIndex: 'payload', key: 'payload', width: 280, ellipsis: true },
    {
      title: t('notificationPush.colStatus'), dataIndex: 'status', key: 'status', width: 80,
      render: (v: string) => <Tag color={v === 'success' ? 'green' : 'red'}>{v === 'success' ? t('notificationPush.statusSuccess') : t('notificationPush.statusFailed')}</Tag>,
    },
    { title: t('notificationPush.colErrorMessage'), dataIndex: 'error_message', key: 'error_message', width: 200, ellipsis: true },
    { title: t('notificationPush.colSentAt'), dataIndex: 'sent_at', key: 'sent_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
  ];

  useEffect(() => { fetchChannels(); }, []);

  const handleTabChange = (key: string) => {
    setActiveTab(key);
    if (key === 'subscriptions') fetchSubscriptions();
    if (key === 'logs') fetchLogs();
  };

  return (
    <>
      <PageHeader
        title={t('menu.notificationPush')}
        description={t('pageIntro.notificationPush')}
      />
      <Card>
      <Tabs activeKey={activeTab} onChange={handleTabChange} items={[
        {
          key: 'channels',
          label: t('notificationPush.tabChannels'),
          children: (
            <div>
              <PageToolbar>
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => {
                    setEditingChannelId(null);
                    setChannelType('wechat_bot');
                    channelForm.resetFields();
                    setChannelModalOpen(true);
                  }}
                >
                  {t('notificationPush.addChannel')}
                </Button>
              </PageToolbar>
              <Table
                dataSource={channels}
                columns={channelColumns}
                rowKey="id"
                loading={channelLoading}
                pagination={false}
                scroll={tableScroll(900)}
                locale={createTableLocale(t('common.noData'))}
                size="middle"
              />
            </div>
          ),
        },
        {
          key: 'subscriptions',
          label: t('notificationPush.tabSubscriptions'),
          children: subLoading ? (
            <div style={{ textAlign: 'center', padding: 40 }}><Spin /></div>
          ) : (
            <div>
              <div style={{ marginBottom: 12, color: '#888', fontSize: 13 }}>
                {t('notificationPush.subscriptionHint')}
              </div>
              <Table
                dataSource={channels}
                rowKey="id"
                pagination={false}
                size="small"
                scroll={tableScroll(900)}
                locale={createTableLocale(t('common.noData'))}
                columns={[
                  { title: t('notificationPush.colChannel'), dataIndex: 'name', key: 'name', width: 160,
                    render: (v: string, r: ChannelItem) => (
                      <span>{v} <Tag color={CHANNEL_TYPE_COLORS[r.channel_type]} style={{ marginLeft: 4 }}>{CHANNEL_TYPE_LABEL_KEYS[r.channel_type] ? t(CHANNEL_TYPE_LABEL_KEYS[r.channel_type]) : r.channel_type}</Tag></span>
                    ),
                  },
                  ...eventTypes.map(evt => ({
                    title: EVENT_LABEL_KEYS[evt] ? t(EVENT_LABEL_KEYS[evt]) : evt,
                    key: evt,
                    width: 100,
                    align: 'center' as const,
                    render: (_: unknown, record: ChannelItem) => (
                      <Checkbox
                        checked={(subscriptions[record.id] || []).includes(evt)}
                        onChange={(e) => handleToggleSub(record.id, evt, e.target.checked)}
                      />
                    ),
                  })),
                ]}
              />
              <div style={{ marginTop: 16 }}>
                <Button type="primary" loading={subSaving} onClick={handleSaveSubscriptions}>
                  {t('notificationPush.saveSubscriptionConfig')}
                </Button>
              </div>
            </div>
          ),
        },
        {
          key: 'logs',
          label: t('notificationPush.tabLogs'),
          children: (
            <Table
              dataSource={logs}
              columns={logColumns}
              rowKey="id"
              loading={logLoading}
              pagination={createStandardPagination({ pageSize: 20, showSizeChanger: false })}
              scroll={tableScroll(1280)}
              locale={createTableLocale(t('common.noData'))}
              size="small"
            />
          ),
        },
      ]} />

      {/* Channel modal */}
      <Modal
        title={editingChannelId ? t('notificationPush.editChannel') : t('notificationPush.addChannel')}
        open={channelModalOpen}
        onOk={handleSaveChannel}
        onCancel={() => { setChannelModalOpen(false); channelForm.resetFields(); setEditingChannelId(null); }}
        destroyOnClose
        width={520}
      >
        <Form form={channelForm} layout="vertical" initialValues={{ channel_type: 'wechat_bot', enabled: true, smtp_port: 465, smtp_use_ssl: true }}>
          <Form.Item name="channel_type" label={t('notificationPush.channelType')} rules={[{ required: true }]}>
            <Select
              options={CHANNEL_TYPE_OPTION_KEYS.map(o => ({ label: t(o.labelKey), value: o.value }))}
              disabled={!!editingChannelId}
              onChange={(v) => setChannelType(v)}
            />
          </Form.Item>
          <Form.Item name="name" label={t('notificationPush.colChannelName')} rules={[{ required: true, message: t('notificationPush.pleaseEnterName') }]}>
            <Input placeholder={t('notificationPush.channelNamePlaceholder')} />
          </Form.Item>
          <Form.Item name="enabled" label={t('notificationPush.enable')} valuePropName="checked">
            <Switch />
          </Form.Item>

          {/* wechat_bot / dingtalk_bot */}
          {(channelType === 'wechat_bot' || channelType === 'dingtalk_bot') && (
            <Form.Item
              name="webhook_url"
              label="Webhook URL"
              rules={editingChannelId ? [] : [{ required: true, message: t('notificationPush.pleaseEnterWebhookUrl') }]}
            >
              <Input placeholder={editingChannelId ? t('notificationPush.leaveBlankKeep') : 'https://...'} />
            </Form.Item>
          )}

          {/* webhook */}
          {channelType === 'webhook' && (
            <>
              <Form.Item
                name="webhook_url"
                label="Webhook URL"
                rules={editingChannelId ? [] : [{ required: true, message: t('notificationPush.pleaseEnterUrl') }]}
              >
                <Input placeholder={editingChannelId ? t('notificationPush.leaveBlankKeep') : 'https://...'} />
              </Form.Item>
              <Form.Item name="webhook_secret" label={t('notificationPush.signatureSecretLabel')}>
                <Input placeholder={editingChannelId ? t('notificationPush.leaveBlankKeep') : t('notificationPush.hmacSignaturePlaceholder')} />
              </Form.Item>
            </>
          )}

          {/* email */}
          {channelType === 'email' && (
            <>
              <Form.Item name="smtp_host" label={t('notificationPush.smtpHostLabel')} rules={[{ required: true, message: t('notificationPush.pleaseEnterSmtpHost') }]}>
                <Input placeholder="smtp.example.com" />
              </Form.Item>
              <Form.Item name="smtp_port" label={t('notificationPush.portLabel')}>
                <Input type="number" placeholder="465" />
              </Form.Item>
              <Form.Item name="smtp_username" label={t('notificationPush.usernameLabel')}>
                <Input placeholder="user@example.com" />
              </Form.Item>
              <Form.Item name="smtp_password" label={t('notificationPush.passwordLabel')}>
                <Input.Password placeholder={t('notificationPush.leaveBlankKeep')} />
              </Form.Item>
              <Form.Item name="smtp_from_email" label={t('notificationPush.fromEmailLabel')}>
                <Input placeholder="noreply@example.com" />
              </Form.Item>
              <Form.Item name="smtp_to_emails" label={t('notificationPush.toEmailsLabel')} rules={[{ required: true, message: t('notificationPush.pleaseEnterRecipient') }]}>
                <Input placeholder="a@example.com, b@example.com" />
              </Form.Item>
              <Form.Item name="smtp_use_ssl" label={t('notificationPush.useSslLabel')} valuePropName="checked">
                <Switch />
              </Form.Item>
            </>
          )}
        </Form>
      </Modal>
      </Card>
    </>
  );
}
