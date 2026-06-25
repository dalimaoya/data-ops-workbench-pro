import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Empty, List, Popover, Space, Tag, Typography } from 'antd';
import { BellOutlined, CheckOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { fetchNotifications, markNotificationRead, markAllNotificationsRead } from '../api';
import type { NotificationItem } from '../api/types';

const TYPE_COLOR: Record<string, string> = { info: 'blue', success: 'green', warning: 'gold', error: 'red' };

// 旧通知 related_url(旧前端路由)→ 新 console 路由;未命中则不跳转,避免跳到已删页面。
export function mapNotifyUrl(u: string | null | undefined): string | null {
  if (!u || !u.startsWith('/')) return null;
  if (u.startsWith('/form-fill') || u.startsWith('/filling')) return '/filling/workbench';
  if (u.startsWith('/approval')) return '/approval/todo';
  if (u.startsWith('/log-center') || u.startsWith('/logs') || u.startsWith('/scheduler')) return '/logs';
  if (u.startsWith('/data-maintenance') || u.startsWith('/data')) return '/data/tables';
  if (u.startsWith('/tasks')) return '/tasks';
  return null;
}

const fmtTime = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 16) : '');

export default function NotificationBell() {
  const navigate = useNavigate();
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);

  const load = useCallback(() => {
    fetchNotifications({ page_size: 10 }).then((r) => { setItems(r.items); setUnread(r.unread_count); }).catch(() => undefined);
  }, []);
  // 挂载即拉 + 30s 轮询。
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);

  const onItem = async (it: NotificationItem) => {
    if (!it.is_read) { try { await markNotificationRead(it.id); } catch { /* ignore */ } }
    setOpen(false);
    load();
    const target = mapNotifyUrl(it.related_url);
    if (target) navigate(target);
  };
  const onReadAll = async () => { try { await markAllNotificationsRead(); } catch { /* ignore */ } load(); };

  const panel = (
    <div style={{ width: 340 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 12px', borderBottom: '1px solid #f0f0f0' }}>
        <Typography.Text strong>通知</Typography.Text>
        <Button type="link" size="small" icon={<CheckOutlined />} disabled={!unread} onClick={onReadAll}>全部已读</Button>
      </div>
      {items.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无通知" style={{ padding: '24px 0' }} />
      ) : (
        <List
          size="small"
          style={{ maxHeight: 380, overflow: 'auto' }}
          dataSource={items}
          renderItem={(it) => (
            <List.Item style={{ padding: '10px 12px', cursor: 'pointer', background: it.is_read ? '#fff' : '#f0f7ff' }} onClick={() => onItem(it)}>
              <Space orientation="vertical" size={2} style={{ width: '100%' }}>
                <Space size={6}>
                  <Tag color={TYPE_COLOR[it.type] ?? 'default'} style={{ marginInlineEnd: 0 }}>{it.type}</Tag>
                  <Typography.Text strong style={{ fontSize: 13 }}>{it.title}</Typography.Text>
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 12 }} ellipsis>{it.message}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 11 }}>{fmtTime(it.created_at)}</Typography.Text>
              </Space>
            </List.Item>
          )}
        />
      )}
      <div style={{ borderTop: '1px solid #f0f0f0', textAlign: 'center' }}>
        <Button type="link" size="small" onClick={() => { setOpen(false); navigate('/notifications'); }}>查看全部</Button>
      </div>
    </div>
  );

  // Badge 包在外层、Popover 直接挂在 Button 上:Popover 的触发子节点必须是能接收 onClick/ref
  // 的单一元素(Badge 的 span 不能可靠转发点击),否则下拉打不开。
  return (
    <Badge count={unread} size="small" offset={[-2, 2]}>
      <Popover open={open} onOpenChange={setOpen} trigger="click" placement="bottomRight" content={panel} styles={{ content: { padding: 0 } }}>
        <Button type="text" icon={<BellOutlined style={{ fontSize: 18 }} />} />
      </Popover>
    </Badge>
  );
}
