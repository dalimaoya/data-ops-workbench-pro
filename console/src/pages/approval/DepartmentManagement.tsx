import { useEffect, useMemo, useState } from 'react';
import {
  Card, Tree, Space, Button, Input, Typography, Modal, Form, TreeSelect,
  Select, App, Popconfirm, Empty, Tag, Switch,
} from 'antd';
import {
  PlusOutlined, DeleteOutlined, ReloadOutlined, SwapOutlined,
  ApartmentOutlined, UserOutlined, TeamOutlined,
} from '@ant-design/icons';
import type { DataNode } from 'antd/es/tree';
import {
  fetchDepartments, fetchUsers, createDepartment, updateDepartment,
  moveDepartment, deleteDepartment,
} from '../../api';
import type { Department, UserLite } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

export default function DepartmentManagement() {
  const { message } = App.useApp();
  const [depts, setDepts] = useState<Department[]>([]);
  const [users, setUsers] = useState<UserLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<number | null>(null);
  const [createOpen, setCreateOpen] = useState<{ parentId: number | null } | null>(null);
  const [moveOpen, setMoveOpen] = useState(false);
  const [moveTarget, setMoveTarget] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [moving, setMoving] = useState(false);
  const [editForm] = Form.useForm();
  const [createForm] = Form.useForm();

  const load = () => {
    setLoading(true);
    Promise.all([fetchDepartments(), fetchUsers().catch(() => [] as UserLite[])])
      .then(([d, u]) => { setDepts(d); setUsers(u); })
      .catch((e) => { message.error(errText(e)); })
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  const current = useMemo(() => depts.find((d) => d.id === selected) ?? null, [depts, selected]);

  // 选中部门 → 回填编辑表单
  useEffect(() => {
    if (current) {
      editForm.setFieldsValue({
        dept_name: current.dept_name,
        dept_code: current.dept_code ?? undefined,
        leader_user_id: current.leader_user_id ?? undefined,
        status: current.status === 'enabled',
        remark: current.remark ?? undefined,
      });
    }
  }, [current, editForm]);

  const userOptions = users.map((u) => ({ value: u.id, label: `${u.display_name || u.username}（${u.username}）` }));

  const treeData: DataNode[] = useMemo(() => {
    const childMap = new Map<number | null, Department[]>();
    depts.forEach((d) => childMap.set(d.parent_id, [...(childMap.get(d.parent_id) ?? []), d]));
    const build = (parent: number | null): DataNode[] =>
      (childMap.get(parent) ?? []).map((d) => ({
        key: String(d.id),
        title: (
          <Space size={6}>
            <span>{d.dept_name}</span>
            {d.leader_name && <Tag color="blue" icon={<UserOutlined />} style={{ marginInlineEnd: 0, transform: 'scale(0.85)' }}>{d.leader_name}</Tag>}
            {d.status === 'disabled' && <Tag style={{ marginInlineEnd: 0, transform: 'scale(0.85)' }}>停用</Tag>}
          </Space>
        ),
        icon: <ApartmentOutlined />,
        children: build(d.id),
      }));
    return build(null);
  }, [depts]);

  // 移动目标:全部部门树,排除自身 + 自身子树(防环);-1 = 顶层
  const moveTreeData = useMemo(() => {
    const childMap = new Map<number | null, Department[]>();
    depts.forEach((d) => childMap.set(d.parent_id, [...(childMap.get(d.parent_id) ?? []), d]));
    const descend = (pid: number): number[] => (childMap.get(pid) ?? []).reduce<number[]>((acc, c) => [...acc, c.id, ...descend(c.id)], []);
    const exclude = selected != null ? new Set<number>([selected, ...descend(selected)]) : new Set<number>();
    const build = (parent: number | null): any[] =>
      (childMap.get(parent) ?? []).filter((d) => !exclude.has(d.id)).map((d) => ({ value: d.id, title: d.dept_name, children: build(d.id) }));
    return [{ value: -1, title: '顶层（无上级）' }, ...build(null)];
  }, [depts, selected]);

  const doCreate = () => {
    createForm.validateFields().then(async (vals) => {
      setCreating(true);
      try {
        await createDepartment({
          dept_name: vals.dept_name,
          parent_id: createOpen?.parentId ?? null,
          dept_code: vals.dept_code || null,
          leader_user_id: vals.leader_user_id ?? null,
          remark: vals.remark || null,
        });
        message.success('已新建部门');
        setCreateOpen(null); createForm.resetFields();
        load();
      } catch (e) { message.error(errText(e)); }
      finally { setCreating(false); }
    });
  };

  const doSave = () => {
    if (!current) return;
    editForm.validateFields().then(async (vals) => {
      setSaving(true);
      try {
        await updateDepartment(current.id, {
          dept_name: vals.dept_name,
          dept_code: vals.dept_code || null,
          leader_user_id: vals.leader_user_id ?? null, // 显式 null = 清空负责人
          status: vals.status ? 'enabled' : 'disabled',
          remark: vals.remark || null,
        });
        message.success('已保存');
        load();
      } catch (e) { message.error(errText(e)); }
      finally { setSaving(false); }
    });
  };

  const doMove = async () => {
    if (selected == null) return;
    setMoving(true);
    try {
      await moveDepartment(selected, moveTarget === -1 ? null : moveTarget);
      message.success('已移动');
      setMoveOpen(false);
      load();
    } catch (e) { message.error(errText(e)); }
    finally { setMoving(false); }
  };

  const doDelete = async () => {
    if (selected == null) return;
    try {
      const r = await deleteDepartment(selected);
      message.success(`已删除部门（含子部门共 ${r.deleted_department_count} 个）`);
      setSelected(null);
      load();
    } catch (e) { message.error(errText(e)); }
  };

  return (
    <Card styles={{ body: { padding: 0 } }}>
      <div style={{ display: 'flex', minHeight: 560 }}>
        {/* 左:部门树 */}
        <div style={{ width: 320, borderRight: '1px solid #f0f0f0', padding: 12, flexShrink: 0 }}>
          <Space style={{ marginBottom: 8, width: '100%', justifyContent: 'space-between' }}>
            <Typography.Text strong>组织架构</Typography.Text>
            <Space size={2}>
              <Button size="small" type="text" icon={<ReloadOutlined />} title="刷新" onClick={load} />
              <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => { createForm.resetFields(); setCreateOpen({ parentId: null }); }}>顶级部门</Button>
            </Space>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>组织级 · 跨项目共享 · 审批/任务下发的基础</Typography.Text>
          {depts.length === 0 && !loading
            ? <Empty description="暂无部门,先新建顶级部门" style={{ marginTop: 48 }} />
            : (
              <Tree
                key={`dept-tree-${depts.length}`}
                showIcon blockNode defaultExpandAll
                selectedKeys={selected != null ? [String(selected)] : []}
                treeData={treeData}
                onSelect={(keys) => setSelected(keys[0] != null ? Number(keys[0]) : null)}
              />
            )}
        </div>

        {/* 右:部门详情 / 编辑 */}
        <div style={{ flex: 1, padding: 20, minWidth: 0 }}>
          {!current ? (
            <Empty description="从左侧选择一个部门查看 / 编辑,或新建顶级部门" style={{ marginTop: 80 }} />
          ) : (
            <>
              <Space style={{ marginBottom: 16, width: '100%', justifyContent: 'space-between' }} wrap>
                <Typography.Title level={5} style={{ margin: 0 }}><TeamOutlined /> {current.dept_name}</Typography.Title>
                <Space wrap>
                  <Button icon={<PlusOutlined />} onClick={() => { createForm.resetFields(); setCreateOpen({ parentId: current.id }); }}>子部门</Button>
                  <Button icon={<SwapOutlined />} onClick={() => { setMoveTarget(current.parent_id ?? -1); setMoveOpen(true); }}>移动</Button>
                  <Popconfirm title="删除该部门?" description="将连同子部门一起删除,其下成员的部门归属会被清空" onConfirm={doDelete} okText="删除" cancelText="取消" okButtonProps={{ danger: true }}>
                    <Button danger icon={<DeleteOutlined />}>删除</Button>
                  </Popconfirm>
                </Space>
              </Space>
              <Form form={editForm} layout="vertical" style={{ maxWidth: 520 }}>
                <Form.Item label="部门名称" name="dept_name" rules={[{ required: true, message: '请输入部门名称' }]}>
                  <Input placeholder="如:财政局 / 预算科" />
                </Form.Item>
                <Form.Item label="部门编码" name="dept_code" extra="可选,用于与 OA / 业务系统对接映射">
                  <Input placeholder="如:CZ-001" allowClear />
                </Form.Item>
                <Form.Item label="部门负责人" name="leader_user_id" extra="审批流「部门负责人审批」节点会指向此人">
                  <Select allowClear showSearch optionFilterProp="label" placeholder="选择负责人(可清空)" options={userOptions} />
                </Form.Item>
                <Form.Item label="状态" name="status" valuePropName="checked">
                  <Switch checkedChildren="启用" unCheckedChildren="停用" />
                </Form.Item>
                <Form.Item label="备注" name="remark">
                  <Input.TextArea rows={2} placeholder="可选" allowClear />
                </Form.Item>
                <Button type="primary" loading={saving} onClick={doSave}>保存</Button>
              </Form>
            </>
          )}
        </div>
      </div>

      {/* 新建部门 */}
      <Modal title={createOpen?.parentId != null ? '新建子部门' : '新建顶级部门'} open={!!createOpen} forceRender
        confirmLoading={creating}
        onCancel={() => setCreateOpen(null)} onOk={doCreate} okText="创建" cancelText="取消">
        {createOpen?.parentId != null && (
          <Typography.Paragraph type="secondary">上级部门:{depts.find((d) => d.id === createOpen.parentId)?.dept_name}</Typography.Paragraph>
        )}
        <Form form={createForm} layout="vertical" style={{ marginTop: 8 }}>
          <Form.Item label="部门名称" name="dept_name" rules={[{ required: true, message: '请输入部门名称' }]}>
            <Input placeholder="如:财政局" />
          </Form.Item>
          <Form.Item label="部门编码" name="dept_code">
            <Input placeholder="可选" allowClear />
          </Form.Item>
          <Form.Item label="部门负责人" name="leader_user_id">
            <Select allowClear showSearch optionFilterProp="label" placeholder="可选" options={userOptions} />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input.TextArea rows={2} placeholder="可选" allowClear />
          </Form.Item>
        </Form>
      </Modal>

      {/* 移动部门 */}
      <Modal title="移动部门" open={moveOpen} confirmLoading={moving} onCancel={() => setMoveOpen(false)} onOk={doMove} okText="移动" cancelText="取消">
        <Typography.Paragraph type="secondary">把「{current?.dept_name}」挂到:</Typography.Paragraph>
        <TreeSelect style={{ width: '100%' }} treeData={moveTreeData} treeDefaultExpandAll value={moveTarget ?? undefined} onChange={setMoveTarget} placeholder="选择上级部门" />
      </Modal>
    </Card>
  );
}
