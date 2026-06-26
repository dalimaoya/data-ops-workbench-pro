import { useMemo } from 'react';
import { Layout, Menu, Select, Avatar, Tag, Space, Typography, Dropdown } from 'antd';
import { UserOutlined, DownOutlined, LogoutOutlined } from '@ant-design/icons';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { NAV, TITLES } from './nav';
import { useProject } from '../context/ProjectContext';
import { useAuth } from '../context/AuthContext';
import NotificationBell from '../components/NotificationBell';
import LicenseBanner from '../components/LicenseBanner';

const { Header, Sider, Content } = Layout;

export default function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const { projects, currentProjectId, current, setCurrentProjectId } = useProject();
  const { user, logout } = useAuth();

  const menuItems = useMemo(
    () =>
      NAV.map((g) => ({
        key: g.key,
        icon: g.icon,
        label: g.label,
        disabled: g.disabled,
        children: g.children?.map((c) => ({ key: c.key, label: c.label })),
      })),
    [],
  );

  const selectedKey = location.pathname;
  const openKey = NAV.find((g) => g.children?.some((c) => selectedKey.startsWith(c.key)))?.key;
  const title = TITLES[selectedKey]
    ?? Object.entries(TITLES).find(([k]) => selectedKey.startsWith(k))?.[1]
    ?? '控制台';

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider width={240} theme="dark">
        <div style={{ height: 64, display: 'flex', alignItems: 'center', gap: 11, padding: '0 16px', color: '#fff', overflow: 'hidden', whiteSpace: 'nowrap', borderBottom: '1px solid rgba(255,255,255,.08)' }}>
          <div style={{ width: 34, height: 34, borderRadius: 12, background: 'linear-gradient(145deg,#2f7cff,#0ea5b7)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 16, flexShrink: 0, boxShadow: '0 8px 20px rgba(31,100,232,.35), inset 0 1px 0 rgba(255,255,255,.4)' }}>填</div>
          <div style={{ lineHeight: 1.25, minWidth: 0 }}>
            <div style={{ fontSize: 14, fontWeight: 700, whiteSpace: 'nowrap' }}>智能数据填报管理平台</div>
            <div style={{ fontSize: 11, color: '#8fb0d5', marginTop: 2, whiteSpace: 'nowrap' }}>Smart Data Reporting</div>
          </div>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey]}
          defaultOpenKeys={openKey ? [openKey] : ['project-space']}
          items={menuItems}
          onClick={({ key }) => { if (key.startsWith('/')) navigate(key); }}
        />
      </Sider>

      <Layout>
        <Header style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '0 20px', flexWrap: 'nowrap', overflow: 'hidden' }}>
          <Typography.Text strong style={{ fontSize: 16, whiteSpace: 'nowrap' }}>{title}</Typography.Text>
          <Space size={16} style={{ flexShrink: 0 }}>
            <NotificationBell />
            <Space size={6}>
              <span style={{ color: 'rgba(0,0,0,0.45)', fontSize: 13, whiteSpace: 'nowrap' }}>当前项目</span>
              <Select
                variant="filled"
                style={{ width: 190 }}
                value={currentProjectId ?? undefined}
                suffixIcon={<DownOutlined />}
                onChange={(v) => setCurrentProjectId(v)}
                options={projects.map((p) => ({
                  value: p.id,
                  label: (
                    <Space>
                      {p.project_name}
                      {p.is_default && <Tag color="blue" style={{ marginInlineEnd: 0 }}>默认</Tag>}
                    </Space>
                  ),
                }))}
              />
            </Space>
            <Dropdown menu={{ items: [{ key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: logout }] }}>
              <Space size={8} style={{ cursor: 'pointer' }}>
                <Avatar size="small" icon={<UserOutlined />} style={{ background: 'linear-gradient(135deg,#2f7cff,#0ea5b7)' }} />
                <span style={{ fontSize: 13 }}>{user?.display_name ?? user?.username ?? 'admin'}</span>
                <DownOutlined style={{ fontSize: 10, color: 'rgba(0,0,0,0.45)' }} />
              </Space>
            </Dropdown>
          </Space>
        </Header>

        <LicenseBanner />

        <Content style={{ margin: 20 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
