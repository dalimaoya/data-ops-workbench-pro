import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  Card, Space, Typography, Tag, App, Skeleton, Input, Statistic, Row, Col, Alert,
  Button, Table, Modal, Form, Select, Drawer, Descriptions, Badge,
} from 'antd';
import { TeamOutlined, PlusOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchRoles, fetchRoleActions, createRole, updateRole, deleteRole } from '../../api';
import type { RoleItem, RoleActionOption } from '../../api/types';
import { useAuth } from '../../context/AuthContext';

// 数据范围分档(P2 才真正强制;当前后端恒按 custom=文件夹授权解析)。仅用于详情展示,不放进编辑表单以免误导。
const DATA_SCOPE_LABEL: Record<string, string> = {
  all: '全部', dept: '本部门', dept_and_child: '本部门及以下', self: '仅本人', custom: '自定义(文件夹授权)',
};

// 角色管理(P1 角色可管理化):动态增删自定义角色 + 配动作上限;系统角色只能改上限不可删,
// 超管/管理员两个内置管理角色能力固定不可改。鉴权权威在后端,前端按钮可见性只是 UX。
export default function RoleManagement() {
  const { message, modal } = App.useApp();
  const { user } = useAuth();
  const isSuperadmin = user?.role === 'superadmin';
  const canManage = isSuperadmin || user?.role === 'admin';

  const [roles, setRoles] = useState<RoleItem[] | null>(null);
  const [actions, setActions] = useState<RoleActionOption[]>([]);
  const [busy, setBusy] = useState(false);
  const [kw, setKw] = useState('');
  const [detail, setDetail] = useState<RoleItem | null>(null);
  const [editing, setEditing] = useState<RoleItem | null>(null); // null=不开;{role_key:''}=新增
  const [form] = Form.useForm();

  const load = () => {
    setRoles(null);
    Promise.all([fetchRoles(), fetchRoleActions()])
      .then(([rs, as]) => { setRoles(rs); setActions(as); })
      .catch((e) => message.error(errText(e)));
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  const actionLabel = useMemo(() => {
    const m: Record<string, string> = {};
    actions.forEach((a) => { m[a.action] = a.label; });
    return m;
  }, [actions]);

  const filtered = useMemo(
    () => (roles ?? []).filter((r) => !kw || r.name.includes(kw) || r.role_key.includes(kw)),
    [roles, kw],
  );

  // 可编辑:管理员域(超管/管理员)能力固定不可改;系统非管理员角色(operator/filler/viewer)的上限仅超管可改;自定义角色 canManage 即可
  const canEdit = (r: RoleItem) => canManage && !r.is_admin && (r.is_system ? isSuperadmin : true);
  const canDelete = (r: RoleItem) => canManage && !r.is_system && !r.is_admin;

  const isCreate = editing != null && editing.role_key === '';

  const openCreate = () => setEditing({ role_key: '', name: '', is_admin: false, is_system: false, status: 'enabled', data_scope: 'custom', actions: [], user_count: 0 });
  const openEdit = (r: RoleItem) => setEditing(r);

  // 在 Modal 内的 Form 挂载后再灌值(destroyOnHidden 下 Form 随开关挂卸),避免"useForm 未连接 Form"告警。
  useEffect(() => {
    if (editing != null) {
      form.setFieldsValue({
        role_key: editing.role_key, name: editing.name, actions: editing.actions,
        // 表单仅提供已强制的 custom/all 两档;库里若是未强制档(dept/self,行为=custom)则归一到 custom 展示
        data_scope: editing.data_scope === 'all' ? 'all' : 'custom',
        status: editing.status, remark: editing.remark ?? '',
      });
    }
  }, [editing, form]);

  const submit = async () => {
    let vals: { role_key: string; name: string; actions: string[]; data_scope: string; status: string; remark?: string };
    try { vals = await form.validateFields(); } catch { return; }
    setBusy(true);
    try {
      if (isCreate) {
        await createRole({ role_key: vals.role_key.trim(), name: vals.name.trim(), actions: vals.actions ?? [], data_scope: vals.data_scope || 'custom', remark: vals.remark || null });
        message.success('角色已创建');
      } else if (editing) {
        await updateRole(editing.role_key, { name: vals.name.trim(), actions: vals.actions ?? [], data_scope: vals.data_scope || 'custom', status: vals.status, remark: vals.remark || null });
        message.success('角色已保存');
      }
      setEditing(null);
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const remove = (r: RoleItem) => {
    modal.confirm({
      title: `删除角色「${r.name}」?`,
      icon: null,
      content: `仅当无用户、文件夹授权、字段级或审批引用该角色时可删。role:${r.role_key}`,
      okText: '删除', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await deleteRole(r.role_key);
          message.success('角色已删除');
          load();
        } catch (e) { message.error(errText(e)); }
      },
    });
  };

  const total = roles?.length ?? 0;
  const systemCount = (roles ?? []).filter((r) => r.is_system).length;

  const columns: ColumnsType<RoleItem> = [
    {
      title: '角色', dataIndex: 'name', key: 'name',
      render: (_: string, r) => (
        <Space size={6}>
          <TeamOutlined style={{ color: r.is_admin ? '#722ed1' : '#1890ff' }} />
          <span>{r.name}</span>
          {r.is_system && <Tag>系统</Tag>}
          {r.is_admin && <Tag color="purple">管理员域</Tag>}
          {r.status === 'disabled' && <Tag color="red">已停用</Tag>}
        </Space>
      ),
    },
    { title: '标识', dataIndex: 'role_key', key: 'role_key', render: (k: string) => <Typography.Text code style={{ fontSize: 12 }}>{k}</Typography.Text> },
    {
      title: '权限点', key: 'actions', width: 110,
      render: (_: unknown, r) => (r.is_admin ? <Tag color="purple">全部</Tag> : <span>{r.actions.length} 项</span>),
    },
    { title: '用户数', dataIndex: 'user_count', key: 'user_count', width: 90 },
    {
      title: '操作', key: 'op', width: 200,
      render: (_: unknown, r) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => setDetail(r)}>详情</Button>
          {canEdit(r) && <Button size="small" type="link" onClick={() => openEdit(r)}>编辑</Button>}
          {canDelete(r) && <Button size="small" type="link" danger onClick={() => remove(r)}>删除</Button>}
        </Space>
      ),
    },
  ];

  if (!roles) return <Card><Skeleton active /></Card>;

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {!canManage && (
        <Alert type="warning" showIcon title="只读" description="角色管理仅超级管理员 / 管理员可修改,当前账号为只读浏览。" />
      )}
      <Card>
        <Row gutter={24} align="middle">
          <Col><Statistic title="角色总数" value={total} /></Col>
          <Col><Statistic title="系统角色" value={systemCount} /></Col>
          <Col><Statistic title="自定义角色" value={total - systemCount} /></Col>
          <Col flex="auto" style={{ textAlign: 'right' }}>
            <Space>
              <Input.Search placeholder="搜索 角色名 / 标识" allowClear style={{ width: 240 }} onChange={(e) => setKw(e.target.value)} />
              {canManage && <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新增角色</Button>}
            </Space>
          </Col>
        </Row>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          角色的权限点是"能力上限",与文件夹授权求交后才是有效权限;系统角色无对应配置时按内置上限,超管可覆盖其上限。停用角色会立即冻结其全部授权。
        </Typography.Text>
      </Card>

      <Card size="small">
        <Table<RoleItem> rowKey="role_key" size="small" columns={columns} dataSource={filtered} pagination={false} />
      </Card>

      <Modal
        open={editing != null}
        title={isCreate ? '新增角色' : `编辑角色:${editing?.name ?? ''}`}
        okText={isCreate ? '创建' : '保存'}
        cancelText="取消"
        confirmLoading={busy}
        onOk={submit}
        onCancel={() => setEditing(null)}
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="role_key" label="角色标识"
            tooltip="小写字母开头,仅含小写字母/数字/下划线,2-32 位;创建后不可改"
            rules={isCreate ? [{ required: true, pattern: /^[a-z][a-z0-9_]{1,31}$/, message: '小写字母开头,仅含小写字母/数字/下划线,2-32 位' }] : []}
          >
            <Input placeholder="如 data_auditor" disabled={!isCreate} />
          </Form.Item>
          <Form.Item name="name" label="角色名称" rules={[{ required: true, message: '请输入角色名称' }]}>
            <Input placeholder="如 数据审计员" />
          </Form.Item>
          <Form.Item name="actions" label="权限点(能力上限)">
            <Select
              mode="multiple" allowClear placeholder="选择该角色可拥有的权限点"
              options={actions.map((a) => ({ label: `${a.label}(${a.action})`, value: a.action }))}
            />
          </Form.Item>
          <Form.Item
            name="data_scope" label="数据范围"
            tooltip="自定义=按文件夹授权(默认);全部=该角色的权限点对所有项目/资源生效,无需逐个文件夹授权 —— 但审批权(approve)属职责分离,不随数据范围下放,仍须显式授权或在审批流中指派。本部门 / 仅本人档规划中,暂按自定义生效。"
          >
            <Select options={[
              { label: '自定义(按文件夹授权)', value: 'custom' },
              { label: '全部(上限内可见所有资源,免授权)', value: 'all' },
            ]} />
          </Form.Item>
          {!isCreate && (
            <Form.Item name="status" label="状态">
              <Select options={[{ label: '启用', value: 'enabled' }, { label: '停用', value: 'disabled' }]} />
            </Form.Item>
          )}
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} placeholder="可选" />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer open={!!detail} onClose={() => setDetail(null)} width={460} title={detail?.name}>
        {detail && (
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label="角色名称">{detail.name}</Descriptions.Item>
            <Descriptions.Item label="标识"><Typography.Text code>{detail.role_key}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="类型">{detail.is_system ? '系统角色' : '自定义角色'}{detail.is_admin ? ' · 管理员域' : ''}</Descriptions.Item>
            <Descriptions.Item label="状态"><Badge status={detail.status === 'enabled' ? 'success' : 'error'} text={detail.status === 'enabled' ? '启用' : '停用'} /></Descriptions.Item>
            <Descriptions.Item label="数据范围">{DATA_SCOPE_LABEL[detail.data_scope] ?? detail.data_scope}<Typography.Text type="secondary" style={{ fontSize: 12 }}>{detail.is_admin ? '（管理员域:全部)' : detail.data_scope === 'all' ? '（上限内全部资源,免授权)' : detail.data_scope === 'custom' ? '（按文件夹授权)' : '（规划中,暂按文件夹授权)'}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="用户数">{detail.user_count}</Descriptions.Item>
            <Descriptions.Item label="权限点">
              {detail.is_admin ? <Tag color="purple">全部权限</Tag> : (
                detail.actions.length
                  ? <Space size={[4, 4]} wrap>{detail.actions.map((a) => <Tag key={a}>{actionLabel[a] ?? a}</Tag>)}</Space>
                  : <Typography.Text type="secondary">无</Typography.Text>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="备注">{detail.remark || '—'}</Descriptions.Item>
          </Descriptions>
        )}
      </Drawer>
    </Space>
  );
}
