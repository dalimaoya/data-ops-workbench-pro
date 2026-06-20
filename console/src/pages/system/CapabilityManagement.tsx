import { useEffect, useMemo, useState } from 'react';
import { Card, Switch, Space, Typography, Tag, App, Skeleton, Input, Statistic, Row, Col } from 'antd';
import { SafetyCertificateOutlined } from '@ant-design/icons';
import { fetchCapabilityList, setCapability } from '../../api';
import type { CapabilityItem } from '../../api/types';
import { useCapability } from '../../capability';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

// 能力开关管理页(吸收自 smart-data-platform 的 Capability 管理页):
// 超管启停任意非核心能力,停用后前端 Gate 隐藏 + 后端 require_capability 返 403。
export default function CapabilityManagement() {
  const { message } = App.useApp();
  const { refresh: refreshCaps } = useCapability();
  const [items, setItems] = useState<CapabilityItem[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [kw, setKw] = useState('');

  const load = () => { setItems(null); fetchCapabilityList().then(setItems).catch((e) => message.error(errText(e))); };
  useEffect(load, []);

  const toggle = async (cap: CapabilityItem, enabled: boolean) => {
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

      {groups.map(([l1, caps]) => (
        <Card key={l1} size="small"
          title={<Space><SafetyCertificateOutlined /><span>{l1}</span><Tag>{caps.filter((c) => c.enabled).length}/{caps.length}</Tag></Space>}>
          {caps.map((c, i) => (
            <Row key={c.cap_key} align="middle" style={{ padding: '8px 0', borderTop: i ? '1px solid #f0f0f0' : undefined }}>
              <Col flex="auto">
                <Space orientation="vertical" size={0}>
                  <Space size={6}>
                    <Typography.Text strong>{c.name}</Typography.Text>
                    {c.deprecated && <Tag>已废弃</Tag>}
                    {!c.enabled && <Tag color="red">已停用</Tag>}
                    {c.enabled && !c.default_enabled && <Tag color="blue">非默认开</Tag>}
                  </Space>
                  <Typography.Text type="secondary" code style={{ fontSize: 12 }}>{c.cap_key}</Typography.Text>
                </Space>
              </Col>
              <Col><Switch checked={c.enabled} loading={busy === c.cap_key} onChange={(v) => toggle(c, v)} /></Col>
            </Row>
          ))}
        </Card>
      ))}
    </Space>
  );
}
