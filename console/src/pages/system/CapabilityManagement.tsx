import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import { Card, Switch, Space, Typography, Tag, App, Skeleton, Input, Statistic, Row, Col, Alert, Tooltip, Drawer, Descriptions, Badge, Button } from 'antd';
import {
  SafetyCertificateOutlined, DatabaseOutlined, FormOutlined, ScheduleOutlined, AuditOutlined,
  RobotOutlined, TeamOutlined, ToolOutlined, ApiOutlined,
} from '@ant-design/icons';
import { fetchCapabilityList, setCapability } from '../../api';
import type { CapabilityItem } from '../../api/types';
import { useCapability } from '../../capability';
import { useAuth } from '../../context/AuthContext';

// 按 L1 域的图标 + 主题色(扫读性;吸收自旧插件中心的分类色卡)。按 l1 文案关键字匹配。
function domainMeta(l1: string): { icon: React.ReactNode; color: string } {
  if (l1.includes('数据源') || l1.includes('表纳管') || l1.includes('数据修订') || l1.includes('数据维护')) return { icon: <DatabaseOutlined />, color: '#1890ff' };
  if (l1.includes('填报')) return { icon: <FormOutlined />, color: '#52c41a' };
  if (l1.includes('备份') || l1.includes('回退')) return { icon: <ApiOutlined />, color: '#13c2c2' };
  if (l1.includes('审批') || l1.includes('留痕')) return { icon: <AuditOutlined />, color: '#fa8c16' };
  if (l1.includes('权限') || l1.includes('用户')) return { icon: <TeamOutlined />, color: '#722ed1' };
  if (l1.includes('AI') || l1.includes('智能')) return { icon: <RobotOutlined />, color: '#eb2f96' };
  if (l1.includes('系统') || l1.includes('运维') || l1.includes('调度')) return { icon: <ToolOutlined />, color: '#8c8c8c' };
  return { icon: <SafetyCertificateOutlined />, color: '#1890ff' };
}
const fmtTime = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '—');


// 能力开关管理页(吸收自 smart-data-platform 的 Capability 管理页):
// 超管启停任意非核心能力,停用后前端 Gate 隐藏 + 后端 require_capability 返 403。
export default function CapabilityManagement() {
  const { message, modal } = App.useApp();
  const { refresh: refreshCaps } = useCapability();
  const { user } = useAuth();
  const isSuperadmin = user?.role === 'superadmin'; // 后端 PATCH 仅超管;前端同步只读防误操作
  const [items, setItems] = useState<CapabilityItem[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [kw, setKw] = useState('');
  const [detail, setDetail] = useState<CapabilityItem | null>(null);

  const load = () => { setItems(null); fetchCapabilityList().then(setItems).catch((e) => message.error(errText(e))); };
  useEffect(load, []);

  const doToggle = async (cap: CapabilityItem, enabled: boolean) => {
    setBusy(cap.cap_key);
    try {
      const updated = await setCapability(cap.cap_key, enabled);
      setItems((prev) => (prev ?? []).map((c) => (c.cap_key === cap.cap_key ? updated : c)));
      message.success(`${updated.name} 已${enabled ? '启用' : '停用'}`);
      refreshCaps(); // 让全站 <CapabilityGate> 立即反映,无需刷新
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(null);
    }
  };

  const toggle = (cap: CapabilityItem, enabled: boolean) => {
    if (!enabled) {
      // 停用 = 该能力全平台隐藏 + 后端返 403,二次确认避免误关
      modal.confirm({
        title: `停用「${cap.name}」?`,
        icon: null,
        content: `停用后该能力在全平台隐藏、相关接口返 403(与角色权限正交,不动角色)。cap:${cap.cap_key}`,
        okText: '停用', cancelText: '取消', okButtonProps: { danger: true },
        onOk: () => doToggle(cap, false),
      });
      return;
    }
    doToggle(cap, true);
  };

  const filtered = useMemo(
    () => (items ?? []).filter((c) => !kw || c.name.includes(kw) || c.cap_key.includes(kw) || c.l1.includes(kw)),
    [items, kw],
  );
  const groups = useMemo(() => {
    const m = new Map<string, CapabilityItem[]>();
    filtered.forEach((c) => m.set(c.l1, [...(m.get(c.l1) ?? []), c]));
    return [...m.entries()];
  }, [filtered]);

  const total = items?.length ?? 0;
  const enabledCount = (items ?? []).filter((c) => c.enabled).length;

  if (!items) return <Card><Skeleton active /></Card>;

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {!isSuperadmin && (
        <Alert type="warning" showIcon title="只读" description="能力开关仅超级管理员可修改,当前账号为只读浏览。" />
      )}
      <Card>
        <Row gutter={24} align="middle">
          <Col><Statistic title="能力总数" value={total} /></Col>
          <Col><Statistic title="已启用" value={enabledCount} styles={{ content: { color: '#52c41a' } }} /></Col>
          <Col><Statistic title="已停用" value={total - enabledCount} styles={{ content: { color: total - enabledCount ? '#ff4d4f' : undefined } }} /></Col>
          <Col flex="auto" style={{ textAlign: 'right' }}>
            <Input.Search placeholder="搜索 能力名 / cap key / 域" allowClear style={{ width: 280 }} onChange={(e) => setKw(e.target.value)} />
          </Col>
        </Row>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          超管可启停任意非核心能力;停用后该功能前端隐藏、后端返 403(与角色权限正交,关闭只挡功能不动角色)。
        </Typography.Text>
      </Card>

      {groups.map(([l1, caps]) => {
        const dm = domainMeta(l1);
        return (
        <Card key={l1} size="small"
          title={<Space><span style={{ color: dm.color }}>{dm.icon}</span><span>{l1}</span><Tag color={dm.color}>{caps.filter((c) => c.enabled).length}/{caps.length}</Tag></Space>}>
          {caps.map((c, i) => (
            <Row key={c.cap_key} align="middle" style={{ padding: '8px 0', borderTop: i ? '1px solid #f0f0f0' : undefined }}>
              <Col flex="auto">
                <Space orientation="vertical" size={0}>
                  <Space size={6}>
                    <Tooltip title={c.l2 || c.name}><Typography.Text strong style={{ cursor: 'help' }}>{c.name}</Typography.Text></Tooltip>
                    {c.deprecated && <Tag>已废弃</Tag>}
                    {!c.enabled && <Tag color="red">已停用</Tag>}
                    {c.enabled && !c.default_enabled && <Tag color="blue">非默认开</Tag>}
                  </Space>
                  <Typography.Text type="secondary" code style={{ fontSize: 12 }}>{c.cap_key}</Typography.Text>
                </Space>
              </Col>
              <Col>
                <Space size={4}>
                  <Button size="small" type="link" onClick={() => setDetail(c)}>详情</Button>
                  <Tooltip title={isSuperadmin ? '' : '仅超管可改'}>
                    <Switch checked={c.enabled} loading={busy === c.cap_key} disabled={!isSuperadmin} onChange={(v) => toggle(c, v)} />
                  </Tooltip>
                </Space>
              </Col>
            </Row>
          ))}
        </Card>
        );
      })}

      <Drawer
        open={!!detail}
        onClose={() => setDetail(null)}
        width={460}
        title={detail ? <Space><span style={{ color: domainMeta(detail.l1).color }}>{domainMeta(detail.l1).icon}</span>{detail.name}</Space> : ''}
      >
        {detail && (
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label="能力名">{detail.name}</Descriptions.Item>
            <Descriptions.Item label="cap key"><Typography.Text code>{detail.cap_key}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="所属域">{detail.l1}</Descriptions.Item>
            <Descriptions.Item label="说明">{detail.l2 || '—'}</Descriptions.Item>
            <Descriptions.Item label="状态"><Badge status={detail.enabled ? 'success' : 'error'} text={detail.enabled ? '已启用' : '已停用'} /></Descriptions.Item>
            <Descriptions.Item label="默认">{detail.default_enabled ? '默认开启' : '默认关闭'}</Descriptions.Item>
            <Descriptions.Item label="最后修改人">{detail.updated_by ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="最后修改时间">{fmtTime(detail.updated_at)}</Descriptions.Item>
            <Descriptions.Item label="备注">{detail.note || '—'}</Descriptions.Item>
          </Descriptions>
        )}
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12 }}>
          停用该能力后:前端相关入口隐藏、后端调用返 403(与角色权限正交,不动角色)。
        </Typography.Paragraph>
      </Drawer>
    </Space>
  );
}
