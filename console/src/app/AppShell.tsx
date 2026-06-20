import { useMemo } from 'react';
import { Layout, Menu, Select, Avatar, Tag, Space, Typography, Dropdown } from 'antd';
import { UserOutlined, DownOutlined, LogoutOutlined } from '@ant-design/icons';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { NAV, TITLES } from './nav';
import { useProject } from '../context/ProjectContext';
import { useAuth } from '../context/AuthContext';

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
      <Sider width={216} theme="dark">
        <div style={{ height: 56, display: 'flex', alignItems: 'center', gap: 10, padding: '0 18px', color: '#fff', overflow: 'hidden', whiteSpace: 'nowrap' }}>
          <div style={{ width: 26, height: 26, borderRadius: 6, background: '#3b5bdb', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 600, fontSize: 15 }}>填</div>
          <span style={{ fontSize: 15, fontWeight: 500, whiteSpace: 'nowrap' }}>数据填报控制台</span>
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
        <Header style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '0 20px', borderBottom: '1px solid #f0f0f0', flexWrap: 'nowrap', overflow: 'hidden' }}>
          <Typography.Text strong style={{ fontSize: 16, whiteSpace: 'nowrap' }}>{title}</Typography.Text>
          <Space size={16} style={{ flexShrink: 0 }}>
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
                <Avatar size="small" icon={<UserOutlined />} style={{ background: '#3b5bdb' }} />
                <span style={{ fontSize: 13 }}>{user?.display_name ?? user?.username ?? 'admin'}</span>
                <DownOutlined style={{ fontSize: 10, color: 'rgba(0,0,0,0.45)' }} />
              </Space>
            </Dropdown>
          </Space>
        </Header>

        <Content style={{ margin: 20 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
