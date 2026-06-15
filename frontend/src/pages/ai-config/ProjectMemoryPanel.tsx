import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  createProjectMemory,
  deleteProjectMemory,
  getProjectMemoryContext,
  listProjectMemory,
  updateProjectMemory,
  type ProjectMemoryEntry,
  type ProjectMemoryPayload,
} from '../../api/projectMemory';
import PageToolbar from '../../components/PageToolbar';
import { useProjectContext } from '../../context/ProjectContext';
import {
  ACTION_COLUMN_WIDTH,
  createStandardPagination,
  createTableLocale,
  renderTableTime,
  tableScroll,
  TIME_COLUMN_WIDTH,
} from '../../utils/tableUi';

const MEMORY_TYPE_OPTIONS = [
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

const STATUS_OPTIONS = [
  { value: 'confirmed', label: '已确认' },
  { value: 'draft', label: '草稿' },
  { value: 'disabled', label: '停用' },
];

const SOURCE_OPTIONS = [
  { value: 'manual', label: '人工维护' },
  { value: 'accepted_ai', label: '采纳 AI' },
  { value: 'import_doc', label: '导入文档' },
  { value: 'db_comment', label: '数据库注释' },
  { value: 'system', label: '系统生成' },
];

const statusColor: Record<string, string> = {
  confirmed: 'green',
  draft: 'gold',
  disabled: 'default',
};

function labelOf(options: Array<{ value: string; label: string }>, value: string) {
  return options.find(option => option.value === value)?.label || value;
}

export default function ProjectMemoryPanel() {
  const { projectId, folderId, currentProject, currentFolder, permissionLoading, hasProjectAction } = useProjectContext();
  const canManageMemory = hasProjectAction('manage_memory');
  const [data, setData] = useState<ProjectMemoryEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [keyword, setKeyword] = useState('');
  const [memoryType, setMemoryType] = useState<string | undefined>();
  const [status, setStatus] = useState<string | undefined>('confirmed');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ProjectMemoryEntry | null>(null);
  const [saving, setSaving] = useState(false);
  const [contextLoading, setContextLoading] = useState(false);
  const [contextOpen, setContextOpen] = useState(false);
  const [contextText, setContextText] = useState('');
  const [form] = Form.useForm<ProjectMemoryPayload>();

  const fetchData = useCallback(async () => {
    if (!projectId) {
      setData([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const res = await listProjectMemory({
        project_id: projectId,
        folder_id: folderId,
        memory_type: memoryType,
        status,
        keyword: keyword || undefined,
        page,
        page_size: pageSize,
      });
      setData(res.data.items);
      setTotal(res.data.total);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '加载项目记忆失败');
    } finally {
      setLoading(false);
    }
  }, [keyword, memoryType, page, pageSize, folderId, projectId, status]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  useEffect(() => {
    setPage(1);
  }, [folderId, projectId]);

  const openCreate = () => {
    if (!canManageMemory) {
      message.warning('当前项目/目录无项目记忆维护权限');
      return;
    }
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      memory_type: memoryType || 'business_term',
      source_type: 'manual',
      status: 'confirmed',
      confidence: 1,
      aliases: [],
    });
    setModalOpen(true);
  };

  const openEdit = (record: ProjectMemoryEntry) => {
    if (!canManageMemory) {
      message.warning('当前项目/目录无项目记忆维护权限');
      return;
    }
    setEditing(record);
    form.setFieldsValue({
      memory_type: record.memory_type,
      key: record.key,
      value: record.value,
      aliases: record.aliases || [],
      source_type: record.source_type,
      confidence: record.confidence,
      status: record.status,
      remark: record.remark || undefined,
    });
    setModalOpen(true);
  };

  const handleSubmit = async (values: ProjectMemoryPayload) => {
    if (!canManageMemory) {
      message.warning('当前项目/目录无项目记忆维护权限');
      return;
    }
    if (!projectId) {
      message.warning('请先选择项目');
      return;
    }
    setSaving(true);
    const payload: ProjectMemoryPayload = {
      ...values,
      project_id: projectId,
      folder_id: folderId,
      aliases: values.aliases || [],
    };
    try {
      if (editing) {
        await updateProjectMemory(editing.id, payload);
        message.success('项目记忆已更新');
      } else {
        await createProjectMemory(payload);
        message.success('项目记忆已创建');
      }
      setModalOpen(false);
      fetchData();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '保存项目记忆失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (record: ProjectMemoryEntry) => {
    if (!canManageMemory) {
      message.warning('当前项目/目录无项目记忆维护权限');
      return;
    }
    try {
      await deleteProjectMemory(record.id);
      message.success('项目记忆已删除');
      fetchData();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '删除项目记忆失败');
    }
  };

  const openContext = async () => {
    if (!canManageMemory) {
      message.warning('当前项目/目录无项目记忆维护权限');
      return;
    }
    if (!projectId) {
      message.warning('请先选择项目');
      return;
    }
    setContextLoading(true);
    try {
      const res = await getProjectMemoryContext({
        project_id: projectId,
        folder_id: folderId,
        limit: 100,
      });
      setContextText(res.data.context_text || '当前项目暂无可用的已确认记忆');
      setContextOpen(true);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '生成上下文失败');
    } finally {
      setContextLoading(false);
    }
  };

  const columns: ColumnsType<ProjectMemoryEntry> = [
    {
      title: '类型',
      dataIndex: 'memory_type',
      width: 110,
      render: value => labelOf(MEMORY_TYPE_OPTIONS, value),
    },
    { title: '键', dataIndex: 'key', width: 180, ellipsis: true },
    { title: '值', dataIndex: 'value', width: 240, ellipsis: true },
    {
      title: '别名',
      dataIndex: 'aliases',
      width: 220,
      render: (aliases: string[]) => aliases?.length ? aliases.slice(0, 3).map(alias => (
        <Tag key={alias}>{alias}</Tag>
      )) : '-',
    },
    {
      title: '来源',
      dataIndex: 'source_type',
      width: 110,
      render: value => labelOf(SOURCE_OPTIONS, value),
    },
    {
      title: '置信度',
      dataIndex: 'confidence',
      width: 90,
      render: value => `${Math.round(Number(value || 0) * 100)}%`,
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: value => <Tag color={statusColor[value] || 'default'}>{labelOf(STATUS_OPTIONS, value)}</Tag>,
    },
    { title: '使用次数', dataIndex: 'usage_count', width: 90 },
    { title: '更新时间', dataIndex: 'updated_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: '操作',
      fixed: 'right',
      width: ACTION_COLUMN_WIDTH,
      render: (_, record) => (
        <Space size={4}>
          {canManageMemory ? (
            <>
              <Button type="link" size="small" icon={<EditOutlined />} onClick={() => openEdit(record)}>
                编辑
              </Button>
              <Popconfirm
                title="删除项目记忆"
                description="删除后不会再参与 AI 上下文。"
                okText="删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={() => handleDelete(record)}
              >
                <Button type="link" size="small" danger icon={<DeleteOutlined />}>
                  删除
                </Button>
              </Popconfirm>
            </>
          ) : (
            <Button type="link" size="small" disabled>
              无可执行操作
            </Button>
          )}
        </Space>
      ),
    },
  ];

  const scopeText = [
    currentProject?.project_name || (projectId ? `项目 #${projectId}` : '未选择项目'),
    currentFolder?.path === '/' ? currentFolder.folder_name : currentFolder?.path,
  ].filter(Boolean).join(' / ');
  const noManageTip = '当前账号在此项目/目录没有项目记忆维护权限，可联系管理员在“项目权限”中授予“项目记忆维护”。';
  const permissionPending = permissionLoading && !canManageMemory;
  const alertMessage = permissionPending
    ? '正在校验当前项目记忆权限'
    : canManageMemory
      ? `当前项目记忆范围：${scopeText}`
      : noManageTip;
  const alertDescription = permissionPending
    ? `当前范围：${scopeText || '未选择项目'}。权限校验完成后会显示可维护动作。`
    : canManageMemory
      ? '项目记忆会参与表别名、字段别名、导入映射和表单识别。人工维护记忆优先级最高，AI 采纳结果不会覆盖人工确认内容。'
      : `当前范围：${scopeText || '未选择项目'}。你仍可查看已授权范围内的记忆；维护、删除和上下文预览需要项目记忆维护权限。`;
  const emptyText = !projectId
    ? '请先选择项目空间'
    : permissionPending
      ? '正在校验当前项目记忆权限'
      : !canManageMemory
      ? '当前目录无项目记忆维护权限或无可见记忆'
      : status === 'confirmed'
        ? '当前范围暂无已确认项目记忆，可新增人工维护记忆，或从 AI 字段推荐、智能导入采纳结果沉淀'
        : '暂无符合条件的项目记忆';

  return (
    <>
      <Alert
        type={permissionPending || canManageMemory ? 'info' : 'warning'}
        showIcon
        style={{ marginBottom: 12 }}
        message={alertMessage}
        description={alertDescription}
      />
      <PageToolbar>
        <Select
          allowClear
          placeholder="记忆类型"
          style={{ width: 150 }}
          value={memoryType}
          options={MEMORY_TYPE_OPTIONS}
          onChange={value => { setMemoryType(value); setPage(1); }}
        />
        <Select
          allowClear
          placeholder="状态"
          style={{ width: 120 }}
          value={status}
          options={STATUS_OPTIONS}
          onChange={value => { setStatus(value); setPage(1); }}
        />
        <Input
          allowClear
          prefix={<SearchOutlined />}
          placeholder="搜索键/值/别名"
          style={{ width: 220 }}
          value={keyword}
          onChange={event => setKeyword(event.target.value)}
          onPressEnter={() => { setPage(1); fetchData(); }}
        />
        <Button type="primary" icon={<SearchOutlined />} onClick={() => { setPage(1); fetchData(); }}>
          查询
        </Button>
        <Button icon={<ReloadOutlined />} onClick={() => {
          setKeyword('');
          setMemoryType(undefined);
          setStatus('confirmed');
          setPage(1);
        }}>
          重置
        </Button>
        <Tooltip title={!canManageMemory ? noManageTip : '预览当前项目/目录提供给 AI 的已确认上下文'}>
          <Button icon={<ReloadOutlined />} loading={contextLoading} disabled={!canManageMemory || permissionLoading} onClick={openContext}>
            上下文预览
          </Button>
        </Tooltip>
        <Tooltip title={!canManageMemory ? noManageTip : '新增人工维护记忆，人工记忆优先级高于 AI 采纳结果'}>
          <Button type="primary" icon={<PlusOutlined />} disabled={!canManageMemory || permissionLoading} onClick={openCreate}>
            新增记忆
          </Button>
        </Tooltip>
      </PageToolbar>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        scroll={tableScroll(1360)}
        pagination={createStandardPagination({
          current: page,
          pageSize,
          total,
          showTotal: count => `共 ${count} 条`,
          onChange: (nextPage, nextPageSize) => {
            setPage(nextPage);
            setPageSize(nextPageSize);
          },
        })}
        locale={createTableLocale(emptyText)}
      />

      <Modal
        title={editing ? '编辑项目记忆' : '新增项目记忆'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={saving}
        okText="保存"
        width={720}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
        >
          <Form.Item name="memory_type" label="记忆类型" rules={[{ required: true, message: '请选择记忆类型' }]}>
            <Select options={MEMORY_TYPE_OPTIONS} />
          </Form.Item>
          <Form.Item name="key" label="键" rules={[{ required: true, message: '请输入键' }]}>
            <Input maxLength={255} placeholder="例如：xzqhdm、t_gov_dept、住建" />
          </Form.Item>
          <Form.Item name="value" label="值" rules={[{ required: true, message: '请输入值' }]}>
            <Input.TextArea rows={3} maxLength={2000} placeholder="例如：行政区划代码、政务部门信息表、住房和城乡建设局" />
          </Form.Item>
          <Form.Item name="aliases" label="别名">
            <Select mode="tags" placeholder="输入别名后回车" />
          </Form.Item>
          <Space style={{ width: '100%' }} size={16} align="start">
            <Form.Item name="source_type" label="来源" style={{ flex: 1 }}>
              <Select options={SOURCE_OPTIONS} />
            </Form.Item>
            <Form.Item name="confidence" label="置信度" style={{ width: 160 }}>
              <InputNumber min={0} max={1} step={0.05} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="status" label="状态" style={{ width: 140 }}>
              <Select options={STATUS_OPTIONS} />
            </Form.Item>
          </Space>
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message="人工维护优先"
            description="当同一项目、目录、类型和键已经存在人工维护记忆时，后续 AI 采纳结果只会保留人工记忆，不会自动覆盖。"
          />
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="AI 上下文预览"
        open={contextOpen}
        onCancel={() => setContextOpen(false)}
        footer={null}
        width={760}
      >
        <Input.TextArea value={contextText} rows={14} readOnly />
      </Modal>
    </>
  );
}
