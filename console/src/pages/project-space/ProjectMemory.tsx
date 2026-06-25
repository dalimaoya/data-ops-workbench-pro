import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  App, Alert, Button, Card, Form, Input, Modal, Popconfirm, Select, Skeleton,
  Space, Table, Tag, Typography,
} from 'antd';
import { PlusOutlined, EditOutlined, DeleteOutlined, RobotOutlined, BulbOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useProject } from '../../context/ProjectContext';
import { useAuth } from '../../context/AuthContext';
import {
  fetchProjectMemory, createProjectMemory, updateProjectMemory, deleteProjectMemory, upsertProjectMemory,
} from '../../api';
import type { ProjectMemoryItem } from '../../api/types';
import { ErrorBlock } from '../../components/ErrorBlock';

// 防御式:FastAPI 422 的 detail 是对象数组,直接渲染会崩(Objects are not valid as a React child)。

// 记忆类型(对齐后端 MEMORY_TYPES);AI 识别字段/表名时按这些项目专属定义优先。
const TYPES = [
  { value: 'business_term', label: '业务术语' },
  { value: 'table_alias', label: '表别名' },
  { value: 'field_alias', label: '字段别名' },
  { value: 'department_alias', label: '部门别名' },
  { value: 'enum_dict', label: '枚举字典' },
  { value: 'date_rule', label: '日期规则' },
  { value: 'import_mapping', label: '导入映射' },
  { value: 'validation_rule', label: '校验规则' },
  { value: 'project_doc', label: '项目文档' },
];
const TYPE_LABEL: Record<string, string> = Object.fromEntries(TYPES.map((t) => [t.value, t.label]));
const SOURCE_LABEL: Record<string, string> = { manual: '手填', accepted_ai: 'AI采纳', import_doc: '导入文档', db_comment: '库注释', system: '系统' };
const STATUS_META: Record<string, { label: string; color: string }> = {
  confirmed: { label: '已确认', color: 'green' },
  draft: { label: '草稿', color: 'gold' },
  disabled: { label: '已停用', color: 'default' },
};

// 背景画像三要素,存为 project_doc 类型的约定键(自动进 AI 上下文)。
const PROFILE_KEYS = ['行业', '业务说明', '命名习惯'] as const;
type ProfileKey = (typeof PROFILE_KEYS)[number];
const PROFILE_HINT: Record<ProfileKey, string> = {
  行业: '如:民航机场运行 / 财政预算 / 政务办件 —— 框定 AI 的领域',
  业务说明: '一段话讲清这个项目在做什么、关键业务对象有哪些',
  命名习惯: '如:字段前缀 yjzl_=应急指挥;缩写 PAX=旅客吞吐量、ACFT=航空器',
};

export default function ProjectMemory() {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const { user } = useAuth();
  const canEdit = ['admin', 'operator', 'superadmin'].includes(user?.role ?? '');

  const [items, setItems] = useState<ProjectMemoryItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [profile, setProfile] = useState<Record<ProfileKey, string>>({ 行业: '', 业务说明: '', 命名习惯: '' });
  const [savingProfile, setSavingProfile] = useState(false);
  const [typeFilter, setTypeFilter] = useState<string>('');
  const [kw, setKw] = useState('');
  const [editing, setEditing] = useState<ProjectMemoryItem | 'new' | null>(null);
  const [form] = Form.useForm();

  const load = () => {
    setItems(null);
    setErr(null);
    fetchProjectMemory({ project_id: currentProjectId, page_size: 100 })
      .then((r) => {
        setItems(r.items);
        const prof: Record<ProfileKey, string> = { 行业: '', 业务说明: '', 命名习惯: '' };
        r.items.forEach((it) => {
          if (it.memory_type === 'project_doc' && (PROFILE_KEYS as readonly string[]).includes(it.key)) {
            prof[it.key as ProfileKey] = it.value;
          }
        });
        setProfile(prof);
      })
      .catch((e) => setErr(errText(e)));
  };
  useEffect(load, [currentProjectId]);

  const saveProfile = async () => {
    setSavingProfile(true);
    try {
      let n = 0;
      for (const k of PROFILE_KEYS) {
        const v = (profile[k] || '').trim();
        if (v) { await upsertProjectMemory({ project_id: currentProjectId, memory_type: 'project_doc', key: k, value: v, source_type: 'manual', status: 'confirmed' }); n += 1; }
      }
      message.success(n ? `项目背景已保存(${n} 项)` : '没有可保存的背景内容');
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSavingProfile(false);
    }
  };

  const submitEntry = async () => {
    const vals = await form.validateFields();
    try {
      if (editing === 'new') await createProjectMemory({ project_id: currentProjectId, source_type: 'manual', ...vals });
      else if (editing) await updateProjectMemory(editing.id, vals);
      message.success('已保存');
      setEditing(null);
      load();
    } catch (e) {
      message.error(errText(e));
    }
  };

  const remove = async (it: ProjectMemoryItem) => {
    try { await deleteProjectMemory(it.id); message.success('已删除'); load(); }
    catch (e) { message.error(errText(e)); }
  };

  const tableItems = useMemo(() => (items ?? [])
    .filter((it) => !(it.memory_type === 'project_doc' && (PROFILE_KEYS as readonly string[]).includes(it.key)))
    .filter((it) => !typeFilter || it.memory_type === typeFilter)
    .filter((it) => !kw || it.key.includes(kw) || it.value.includes(kw) || (it.aliases || []).some((a) => a.includes(kw))),
    [items, typeFilter, kw]);

  const columns: ColumnsType<ProjectMemoryItem> = [
    { title: '类型', dataIndex: 'memory_type', width: 96, render: (v) => <Tag color="blue">{TYPE_LABEL[v] ?? v}</Tag> },
    { title: '关键词', dataIndex: 'key', width: 160, render: (v) => <Typography.Text code>{v}</Typography.Text> },
    { title: '含义 / 值', dataIndex: 'value', ellipsis: true },
    { title: '别名', dataIndex: 'aliases', width: 160, render: (a: string[]) => (a?.length ? a.map((x) => <Tag key={x}>{x}</Tag>) : <Typography.Text type="secondary">—</Typography.Text>) },
    { title: '来源', dataIndex: 'source_type', width: 88, render: (v) => <Tag>{SOURCE_LABEL[v] ?? v}</Tag> },
    { title: '置信', dataIndex: 'confidence', width: 64, render: (v: number) => (v ?? 1).toFixed(2) },
    { title: '状态', dataIndex: 'status', width: 84, render: (v) => { const m = STATUS_META[v] ?? { label: v, color: 'default' }; return <Tag color={m.color}>{m.label}</Tag>; } },
    {
      title: '操作', key: 'op', width: 110, fixed: 'right',
      render: (_v, it) => (
        <Space size={0}>
          <Button size="small" type="text" icon={<EditOutlined />} disabled={!canEdit} onClick={() => setEditing(it)} />
          <Popconfirm title="删除该记忆?" disabled={!canEdit} onConfirm={() => remove(it)}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={!canEdit} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  if (err && !items) return <Card><ErrorBlock error={err} onRetry={load} variant="card" /></Card>;
  if (!items) return <Card><Skeleton active /></Card>;

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="给 AI 喂项目背景,识别更准"
        description="这里录入的项目背景与记忆,会在 AI 识别字段/表名、智能填报、校验、预测时作为「项目专属上下文」优先采用——避免把不同项目的同名字段猜成同一含义。人工维护的记忆优先于 AI 自动采纳。"
      />

      {/* 背景画像 */}
      <Card title={<Space><RobotOutlined /><span>项目背景画像</span></Space>}
        extra={canEdit && <Button type="primary" loading={savingProfile} onClick={saveProfile}>保存背景</Button>}>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {PROFILE_KEYS.map((k) => (
            <div key={k}>
              <Typography.Text strong style={{ fontSize: 13 }}>{k}</Typography.Text>
              <Input.TextArea
                style={{ marginTop: 4 }}
                autoSize={{ minRows: k === '业务说明' ? 2 : 1, maxRows: 5 }}
                placeholder={PROFILE_HINT[k]}
                value={profile[k]}
                disabled={!canEdit}
                onChange={(e) => setProfile((p) => ({ ...p, [k]: e.target.value }))}
              />
            </div>
          ))}
        </Space>
      </Card>

      {/* 记忆条目 */}
      <Card
        title={<Space><BulbOutlined /><span>项目记忆条目</span><Tag>{tableItems.length}</Tag></Space>}
        extra={
          <Space>
            <Select
              style={{ width: 130 }} allowClear placeholder="全部类型"
              value={typeFilter || undefined} onChange={(v) => setTypeFilter(v ?? '')}
              options={TYPES}
            />
            <Input.Search placeholder="搜索 关键词/含义/别名" allowClear style={{ width: 220 }} onChange={(e) => setKw(e.target.value)} />
            <Button type="primary" icon={<PlusOutlined />} disabled={!canEdit}
              onClick={() => { setEditing('new'); form.resetFields(); form.setFieldsValue({ memory_type: 'field_alias', status: 'confirmed', aliases: [] }); }}>
              新增记忆
            </Button>
          </Space>
        }
      >
        <Table rowKey="id" size="small" columns={columns} dataSource={tableItems} pagination={{ pageSize: 20, hideOnSinglePage: true }} scroll={{ x: 'max-content' }} />
      </Card>

      <Modal
        title={editing === 'new' ? '新增项目记忆' : '编辑项目记忆'}
        open={!!editing}
        onCancel={() => setEditing(null)}
        onOk={submitEntry}
        okText="保存"
        destroyOnHidden
      >
        <Form form={form} layout="vertical" style={{ marginTop: 12 }}>
          <Form.Item name="memory_type" label="类型" rules={[{ required: true }]}>
            <Select options={TYPES} />
          </Form.Item>
          <Form.Item name="key" label="关键词(字段名/表名/术语)" rules={[{ required: true, message: '请输入关键词' }]}>
            <Input placeholder="如 pax / gov_approval / PAX" />
          </Form.Item>
          <Form.Item name="value" label="含义 / 值" rules={[{ required: true, message: '请输入含义或值' }]}>
            <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} placeholder="如 旅客吞吐量(枚举字典可填:男,女)" />
          </Form.Item>
          <Form.Item name="aliases" label="别名(可选,回车添加)">
            <Select mode="tags" placeholder="同义/历史写法,命中任一即匹配" />
          </Form.Item>
          <Form.Item name="status" label="状态" rules={[{ required: true }]}>
            <Select options={[{ value: 'confirmed', label: '已确认(生效)' }, { value: 'draft', label: '草稿(不进 AI 上下文)' }, { value: 'disabled', label: '已停用' }]} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}
