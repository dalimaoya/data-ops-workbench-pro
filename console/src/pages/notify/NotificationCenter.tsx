import { errText } from '../../utils/err';
import { useEffect, useState } from 'react';
import { App, Button, Card, Segmented, Space, Table, Tag, Typography } from 'antd';
import { CheckOutlined, ReloadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate } from 'react-router-dom';
import { fetchNotifications, markNotificationRead, markAllNotificationsRead } from '../../api';
import type { NotificationItem } from '../../api/types';
import { ErrorBlock } from '../../components/ErrorBlock';
import { mapNotifyUrl } from '../../components/NotificationBell';

const TYPE_COLOR: Record<string, string> = { info: 'blue', success: 'green', warning: 'gold', error: 'red' };
const fmtTime = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '—');

export default function NotificationCenter() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [items, setItems] = useState<NotificationItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [unread, setUnread] = useState(0);
  const [filter, setFilter] = useState<'all' | 'unread'>('all');

  const load = () => {
    setItems(null);
    setErr(null);
    fetchNotifications({ unread: filter === 'unread' ? true : undefined, page_size: 100 })
      .then((r) => { setItems(r.items); setUnread(r.unread_count); })
      .catch((e) => setErr(errText(e)));
  };
  useEffect(load, [filter]);

  const readOne = async (it: NotificationItem) => {
    if (!it.is_read) { try { await markNotificationRead(it.id); } catch (e) { message.error(errText(e)); return; } }
    const target = mapNotifyUrl(it.related_url);
    if (target) navigate(target);
    else load();
  };
  const readAll = async () => {
    try { await markAllNotificationsRead(); message.success('已全部标记已读'); load(); }
    catch (e) { message.error(errText(e)); }
  };

  const columns: ColumnsType<NotificationItem> = [
    { title: '类型', dataIndex: 'type', width: 88, render: (v) => <Tag color={TYPE_COLOR[v] ?? 'default'}>{v}</Tag> },
    { title: '标题', dataIndex: 'title', width: 200, render: (v, r) => <Typography.Text strong={!r.is_read}>{v}</Typography.Text> },
    { title: '内容', dataIndex: 'message', ellipsis: true },
    { title: '时间', dataIndex: 'created_at', width: 168, render: fmtTime },
    { title: '状态', dataIndex: 'is_read', width: 80, render: (v) => (v ? <Tag>已读</Tag> : <Tag color="blue">未读</Tag>) },
    {
      title: '操作', key: 'op', width: 110, fixed: 'right',
      render: (_v, it) => {
        const target = mapNotifyUrl(it.related_url);
        return <Button size="small" type="link" onClick={() => readOne(it)}>{target ? '查看' : (it.is_read ? '—' : '标记已读')}</Button>;
      },
    },
  ];

  if (err && !items) return <Card><ErrorBlock error={err} onRetry={load} variant="card" /></Card>;

  return (
    <Card
      title={<Space>我的通知{unread > 0 && <Tag color="blue">{unread} 未读</Tag>}</Space>}
      extra={
        <Space>
          <Segmented value={filter} onChange={(v) => setFilter(v as 'all' | 'unread')} options={[{ label: '全部', value: 'all' }, { label: '未读', value: 'unread' }]} />
          <Button icon={<CheckOutlined />} disabled={!unread} onClick={readAll}>全部已读</Button>
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
        </Space>
      }
    >
      <Table
        rowKey="id"
        size="small"
        loading={!items}
        columns={columns}
        dataSource={items ?? []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        scroll={{ x: 'max-content' }}
        rowClassName={(r) => (r.is_read ? '' : 'ledger-locked')}
      />
    </Card>
  );
}
