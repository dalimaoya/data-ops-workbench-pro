import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  Card, Space, Typography, Tag, App, Skeleton, Input, Statistic, Row, Col, Alert,
  Button, Table, Modal, Form, Select, Badge,
} from 'antd';
import { UserOutlined, PlusOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import {
  fetchUserList, createUser, updateUser, setUserStatus, resetUserPassword, forceLogoutUser,
  fetchRoles, fetchDepartments,
} from '../../api';
import type { UserAccountItem, RoleItem, Department } from '../../api/types';
import { useAuth } from '../../context/AuthContext';

const fmtTime = (s?: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '—');

// 用户管理(P1):为用户指派角色(含自定义角色)、设主部门、启停、重置密码、强制下线。
// 角色层级 / 末位管理员保护 / 不可指派超管等规则由后端强制,前端按钮可见性仅 UX。
export default function UserManagement() {
  const { message, modal } = App.useApp();
  const { user: me } = useAuth();
  const canManage = me?.role === 'superadmin' || me?.role === 'admin';

  const [users, setUsers] = useState<UserAccountItem[] | null>(null);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [depts, setDepts] = useState<Department[]>([]);
  const [kw, setKw] = useState('');
  const [editing, setEditing] = useState<UserAccountItem | null>(null); // null=不开;id<=0=新增
  const [resetTarget, setResetTarget] = useState<UserAccountItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm();
  const [pwdForm] = Form.useForm();

  const load = () => {
    setUsers(null);
    Promise.all([fetchUserList(), fetchRoles(), fetchDepartments()])
      .then(([us, rs, ds]) => { setUsers(us); setRoles(rs); setDepts(ds); })
      .catch((e) => message.error(errText(e)));
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  const roleName = useMemo(() => {
    const m: Record<string, string> = {};
    roles.forEach((r) => { m[r.role_key] = r.name; });
    return m;
  }, [roles]);
  const deptName = useMemo(() => {
    const m: Record<number, string> = {};
    depts.forEach((d) => { m[d.id] = d.dept_name; });
    return m;
  }, [depts]);

  // 可指派角色:排除超管(任何人都不能经接口指派 superadmin);其余交后端按层级强制
  const assignableRoles = useMemo(
    () => roles.filter((r) => r.role_key !== 'superadmin' && r.status === 'enabled'),
    [roles],
  );

  const isCreate = editing != null && editing.id <= 0;

  useEffect(() => {
    if (editing != null) {
      form.setFieldsValue({
        username: editing.username, display_name: editing.display_name ?? '',
        password: '', role: editing.role || undefined, department_id: editing.department_id ?? undefined,
      });
    }
  }, [editing, form]);

  const filtered = useMemo(
    () => (users ?? []).filter((u) => !kw || u.username.includes(kw) || (u.display_name ?? '').includes(kw)),
    [users, kw],
  );

  const openCreate = () => setEditing({ id: 0, username: '', display_name: '', role: '', status: 'enabled', department_id: null });
  const openEdit = (u: UserAccountItem) => setEditing(u);

  const submit = async () => {
    let v: { username: string; display_name?: string; password?: string; role: string; department_id?: number | null };
    try { v = await form.validateFields(); } catch { return; }
    setBusy(true);
    try {
      if (isCreate) {
        await createUser({ username: v.username.trim(), display_name: v.display_name || null, password: v.password as string, role: v.role, department_id: v.department_id ?? null });
        message.success('用户已创建');
      } else if (editing) {
        await updateUser(editing.id, { display_name: v.display_name, role: v.role, department_id: v.department_id ?? null });
        message.success('用户已保存');
      }
      setEditing(null);
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const submitReset = async () => {
    if (!resetTarget) return;
    let v: { new_password: string };
    try { v = await pwdForm.validateFields(); } catch { return; }
    setBusy(true);
    try {
      await resetUserPassword(resetTarget.id, v.new_password);
      message.success('密码已重置(该用户登录态已失效)');
      setResetTarget(null);
      pwdForm.resetFields();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const toggleStatus = (u: UserAccountItem) => {
    const next = u.status === 'enabled' ? 'disabled' : 'enabled';
    const act = next === 'disabled' ? '停用' : '启用';
    modal.confirm({
      title: `${act}用户「${u.username}」?`, icon: null,
      content: next === 'disabled' ? '停用后该用户无法登录,已签发的登录态在下次请求即失效。' : undefined,
      okText: act, cancelText: '取消', okButtonProps: { danger: next === 'disabled' },
      onOk: async () => {
        try { await setUserStatus(u.id, next); message.success(`已${act}`); load(); }
        catch (e) { message.error(errText(e)); }
      },
    });
  };

  const forceLogout = (u: UserAccountItem) => {
    modal.confirm({
      title: `强制「${u.username}」下线?`, icon: null,
      content: '该用户当前所有已签发的登录态立即失效,需重新登录(无需改密)。',
      okText: '强制下线', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        try { await forceLogoutUser(u.id); message.success('已强制下线'); }
        catch (e) { message.error(errText(e)); }
      },
    });
  };

  const total = users?.length ?? 0;
  const enabledCount = (users ?? []).filter((u) => u.status === 'enabled').length;

  const deptOptions = depts.map((d) => ({ label: d.dept_name, value: d.id }));
  const roleOptions = assignableRoles.map((r) => ({ label: `${r.name}（${r.role_key}）`, value: r.role_key }));

  const columns: ColumnsType<UserAccountItem> = [
    {
      title: '用户', dataIndex: 'username', key: 'username',
      render: (_: string, u) => (
        <Space size={6}>
          <UserOutlined />
          <span>{u.display_name || u.username}</span>
          <Typography.Text type="secondary" code style={{ fontSize: 12 }}>{u.username}</Typography.Text>
        </Space>
      ),
    },
    { title: '角色', dataIndex: 'role', key: 'role', render: (r: string) => <Tag color={r === 'superadmin' || r === 'admin' ? 'purple' : 'blue'}>{roleName[r] ?? r}</Tag> },
    { title: '主部门', dataIndex: 'department_id', key: 'dept', render: (d: number | null) => (d ? (deptName[d] ?? `#${d}`) : <Typography.Text type="secondary">—</Typography.Text>) },
    { title: '状态', dataIndex: 'status', key: 'status', width: 90, render: (s: string) => <Badge status={s === 'enabled' ? 'success' : 'error'} text={s === 'enabled' ? '启用' : '停用'} /> },
    { title: '最后登录', dataIndex: 'last_login_at', key: 'last_login_at', render: (t: string | null) => <Typography.Text type="secondary" style={{ fontSize: 12 }}>{fmtTime(t)}</Typography.Text> },
    {
      title: '操作', key: 'op', width: 280,
      render: (_: unknown, u) => (canManage ? (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => openEdit(u)}>编辑</Button>
          <Button size="small" type="link" onClick={() => toggleStatus(u)}>{u.status === 'enabled' ? '停用' : '启用'}</Button>
          <Button size="small" type="link" onClick={() => setResetTarget(u)}>重置密码</Button>
          <Button size="small" type="link" danger onClick={() => forceLogout(u)}>强制下线</Button>
        </Space>
      ) : <Typography.Text type="secondary">—</Typography.Text>),
    },
  ];

  if (!users) return <Card><Skeleton active /></Card>;

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {!canManage && <Alert type="warning" showIcon title="只读" description="用户管理仅超级管理员 / 管理员可修改,当前账号为只读浏览。" />}
      <Card>
        <Row gutter={24} align="middle">
          <Col><Statistic title="用户总数" value={total} /></Col>
          <Col><Statistic title="已启用" value={enabledCount} styles={{ content: { color: '#52c41a' } }} /></Col>
          <Col><Statistic title="已停用" value={total - enabledCount} styles={{ content: { color: total - enabledCount ? '#ff4d4f' : undefined } }} /></Col>
          <Col flex="auto" style={{ textAlign: 'right' }}>
            <Space>
              <Input.Search placeholder="搜索 用户名 / 姓名" allowClear style={{ width: 240 }} onChange={(e) => setKw(e.target.value)} />
              {canManage && <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新增用户</Button>}
            </Space>
          </Col>
        </Row>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          角色决定能力上限,主部门用于"部门负责人审批 / 按部门下发任务"。停用、重置密码、强制下线都会立即使该用户的登录态失效。
        </Typography.Text>
      </Card>

      <Card size="small">
        <Table<UserAccountItem> rowKey="id" size="small" columns={columns} dataSource={filtered} pagination={{ pageSize: 20, hideOnSinglePage: true }} />
      </Card>

      <Modal
        open={editing != null}
        title={isCreate ? '新增用户' : `编辑用户:${editing?.username ?? ''}`}
        okText={isCreate ? '创建' : '保存'} cancelText="取消"
        confirmLoading={busy} onOk={submit} onCancel={() => setEditing(null)} destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item name="username" label="用户名" rules={isCreate ? [{ required: true, pattern: /^[a-zA-Z0-9_]{4,32}$/, message: '4-32 位字母/数字/下划线' }] : []}>
            <Input placeholder="登录用户名" disabled={!isCreate} />
          </Form.Item>
          <Form.Item name="display_name" label="姓名 / 显示名">
            <Input placeholder="可选" />
          </Form.Item>
          {isCreate && (
            <Form.Item name="password" label="初始密码" rules={[{ required: true, message: '请输入初始密码' }, { pattern: /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,}$/, message: '≥8 位,且含大写、小写、数字' }]}>
              <Input.Password placeholder="≥8 位,含大小写字母与数字" />
            </Form.Item>
          )}
          <Form.Item name="role" label="角色" rules={[{ required: true, message: '请选择角色' }]}>
            <Select placeholder="选择角色" options={roleOptions} showSearch optionFilterProp="label" />
          </Form.Item>
          <Form.Item name="department_id" label="主部门">
            <Select placeholder="(可选)选择主部门" options={deptOptions} allowClear showSearch optionFilterProp="label" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={resetTarget != null}
        title={`重置密码:${resetTarget?.username ?? ''}`}
        okText="重置" cancelText="取消" okButtonProps={{ danger: true }}
        confirmLoading={busy} onOk={submitReset} onCancel={() => { setResetTarget(null); pwdForm.resetFields(); }} destroyOnHidden
      >
        <Alert type="warning" showIcon style={{ marginBottom: 12 }} description="重置后该用户已签发的登录态立即失效,需用新密码重新登录。" />
        <Form form={pwdForm} layout="vertical">
          <Form.Item name="new_password" label="新密码" rules={[{ required: true, message: '请输入新密码' }, { pattern: /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,}$/, message: '≥8 位,且含大写、小写、数字' }]}>
            <Input.Password placeholder="≥8 位,含大小写字母与数字" />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}
