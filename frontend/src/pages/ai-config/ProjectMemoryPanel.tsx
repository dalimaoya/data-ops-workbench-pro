import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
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
  { value: 'business_term', label: 'projectMemory.typeBusinessTerm' },
  { value: 'table_alias', label: 'projectMemory.typeTableAlias' },
  { value: 'field_alias', label: 'projectMemory.typeFieldAlias' },
  { value: 'department_alias', label: 'projectMemory.typeDepartmentAlias' },
  { value: 'enum_dict', label: 'projectMemory.typeEnumDict' },
  { value: 'date_rule', label: 'projectMemory.typeDateRule' },
  { value: 'import_mapping', label: 'projectMemory.typeImportMapping' },
  { value: 'validation_rule', label: 'projectMemory.typeValidationRule' },
  { value: 'project_doc', label: 'projectMemory.typeProjectDoc' },
];

const STATUS_OPTIONS = [
  { value: 'confirmed', label: 'projectMemory.statusConfirmed' },
  { value: 'draft', label: 'projectMemory.statusDraft' },
  { value: 'disabled', label: 'projectMemory.statusDisabled' },
];

const SOURCE_OPTIONS = [
  { value: 'manual', label: 'projectMemory.sourceManual' },
  { value: 'accepted_ai', label: 'projectMemory.sourceAcceptedAi' },
  { value: 'import_doc', label: 'projectMemory.sourceImportDoc' },
  { value: 'db_comment', label: 'projectMemory.sourceDbComment' },
  { value: 'system', label: 'projectMemory.sourceSystem' },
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
  const { t } = useTranslation();
  const memoryTypeOptions = MEMORY_TYPE_OPTIONS.map(option => ({ value: option.value, label: t(option.label) }));
  const statusOptions = STATUS_OPTIONS.map(option => ({ value: option.value, label: t(option.label) }));
  const sourceOptions = SOURCE_OPTIONS.map(option => ({ value: option.value, label: t(option.label) }));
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
      message.error(err?.response?.data?.detail || t('projectMemory.loadFailed'));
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
      message.warning(t('projectMemory.noManagePermission'));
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
      message.warning(t('projectMemory.noManagePermission'));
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
      message.warning(t('projectMemory.noManagePermission'));
      return;
    }
    if (!projectId) {
      message.warning(t('projectMemory.selectProjectFirst'));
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
        message.success(t('projectMemory.updated'));
      } else {
        await createProjectMemory(payload);
        message.success(t('projectMemory.created'));
      }
      setModalOpen(false);
      fetchData();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('projectMemory.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (record: ProjectMemoryEntry) => {
    if (!canManageMemory) {
      message.warning(t('projectMemory.noManagePermission'));
      return;
    }
    try {
      await deleteProjectMemory(record.id);
      message.success(t('projectMemory.deleted'));
      fetchData();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('projectMemory.deleteFailed'));
    }
  };

  const openContext = async () => {
    if (!canManageMemory) {
      message.warning(t('projectMemory.noManagePermission'));
      return;
    }
    if (!projectId) {
      message.warning(t('projectMemory.selectProjectFirst'));
      return;
    }
    setContextLoading(true);
    try {
      const res = await getProjectMemoryContext({
        project_id: projectId,
        folder_id: folderId,
        limit: 100,
      });
      setContextText(res.data.context_text || t('projectMemory.noConfirmedMemory'));
      setContextOpen(true);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('projectMemory.generateContextFailed'));
    } finally {
      setContextLoading(false);
    }
  };

  const columns: ColumnsType<ProjectMemoryEntry> = [
    {
      title: t('projectMemory.colType'),
      dataIndex: 'memory_type',
      width: 110,
      render: value => t(labelOf(MEMORY_TYPE_OPTIONS, value)),
    },
    { title: t('projectMemory.colKey'), dataIndex: 'key', width: 180, ellipsis: true },
    { title: t('projectMemory.colValue'), dataIndex: 'value', width: 240, ellipsis: true },
    {
      title: t('projectMemory.colAliases'),
      dataIndex: 'aliases',
      width: 220,
      render: (aliases: string[]) => aliases?.length ? aliases.slice(0, 3).map(alias => (
        <Tag key={alias}>{alias}</Tag>
      )) : '-',
    },
    {
      title: t('projectMemory.colSource'),
      dataIndex: 'source_type',
      width: 110,
      render: value => t(labelOf(SOURCE_OPTIONS, value)),
    },
    {
      title: t('projectMemory.colConfidence'),
      dataIndex: 'confidence',
      width: 90,
      render: value => `${Math.round(Number(value || 0) * 100)}%`,
    },
    {
      title: t('projectMemory.colStatus'),
      dataIndex: 'status',
      width: 90,
      render: value => <Tag color={statusColor[value] || 'default'}>{t(labelOf(STATUS_OPTIONS, value))}</Tag>,
    },
    { title: t('projectMemory.colUsageCount'), dataIndex: 'usage_count', width: 90 },
    { title: t('projectMemory.colUpdatedAt'), dataIndex: 'updated_at', width: TIME_COLUMN_WIDTH, render: renderTableTime },
    {
      title: t('projectMemory.colAction'),
      fixed: 'right',
      width: ACTION_COLUMN_WIDTH,
      render: (_, record) => (
        <Space size={4}>
          {canManageMemory ? (
            <>
              <Button type="link" size="small" icon={<EditOutlined />} onClick={() => openEdit(record)}>
                {t('projectMemory.edit')}
              </Button>
              <Popconfirm
                title={t('projectMemory.deleteConfirmTitle')}
                description={t('projectMemory.deleteConfirmDesc')}
                okText={t('projectMemory.delete')}
                cancelText={t('projectMemory.cancel')}
                okButtonProps={{ danger: true }}
                onConfirm={() => handleDelete(record)}
              >
                <Button type="link" size="small" danger icon={<DeleteOutlined />}>
                  {t('projectMemory.delete')}
                </Button>
              </Popconfirm>
            </>
          ) : (
            <Button type="link" size="small" disabled>
              {t('projectMemory.noAction')}
            </Button>
          )}
        </Space>
      ),
    },
  ];

  const scopeText = [
    currentProject?.project_name || (projectId ? t('projectMemory.projectNo', { id: projectId }) : t('projectMemory.noProjectSelected')),
    currentFolder?.path === '/' ? currentFolder.folder_name : currentFolder?.path,
  ].filter(Boolean).join(' / ');
  const noManageTip = t('projectMemory.noManageTip');
  const permissionPending = permissionLoading && !canManageMemory;
  const alertMessage = permissionPending
    ? t('projectMemory.verifyingPermission')
    : canManageMemory
      ? t('projectMemory.scopeMessage', { scope: scopeText })
      : noManageTip;
  const alertDescription = permissionPending
    ? t('projectMemory.pendingDescription', { scope: scopeText || t('projectMemory.noProjectSelected') })
    : canManageMemory
      ? t('projectMemory.manageDescription')
      : t('projectMemory.viewOnlyDescription', { scope: scopeText || t('projectMemory.noProjectSelected') });
  const emptyText = !projectId
    ? t('projectMemory.emptySelectProject')
    : permissionPending
      ? t('projectMemory.verifyingPermission')
      : !canManageMemory
      ? t('projectMemory.emptyNoPermission')
      : status === 'confirmed'
        ? t('projectMemory.emptyConfirmed')
        : t('projectMemory.emptyDefault');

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
          placeholder={t('projectMemory.memoryTypePlaceholder')}
          style={{ width: 150 }}
          value={memoryType}
          options={memoryTypeOptions}
          onChange={value => { setMemoryType(value); setPage(1); }}
        />
        <Select
          allowClear
          placeholder={t('projectMemory.statusPlaceholder')}
          style={{ width: 120 }}
          value={status}
          options={statusOptions}
          onChange={value => { setStatus(value); setPage(1); }}
        />
        <Input
          allowClear
          prefix={<SearchOutlined />}
          placeholder={t('projectMemory.searchPlaceholder')}
          style={{ width: 220 }}
          value={keyword}
          onChange={event => setKeyword(event.target.value)}
          onPressEnter={() => { setPage(1); fetchData(); }}
        />
        <Button type="primary" icon={<SearchOutlined />} onClick={() => { setPage(1); fetchData(); }}>
          {t('projectMemory.search')}
        </Button>
        <Button icon={<ReloadOutlined />} onClick={() => {
          setKeyword('');
          setMemoryType(undefined);
          setStatus('confirmed');
          setPage(1);
        }}>
          {t('projectMemory.reset')}
        </Button>
        <Tooltip title={!canManageMemory ? noManageTip : t('projectMemory.contextPreviewTip')}>
          <Button icon={<ReloadOutlined />} loading={contextLoading} disabled={!canManageMemory || permissionLoading} onClick={openContext}>
            {t('projectMemory.contextPreview')}
          </Button>
        </Tooltip>
        <Tooltip title={!canManageMemory ? noManageTip : t('projectMemory.createMemoryTip')}>
          <Button type="primary" icon={<PlusOutlined />} disabled={!canManageMemory || permissionLoading} onClick={openCreate}>
            {t('projectMemory.createMemory')}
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
          showTotal: count => t('projectMemory.total', { count }),
          onChange: (nextPage, nextPageSize) => {
            setPage(nextPage);
            setPageSize(nextPageSize);
          },
        })}
        locale={createTableLocale(emptyText)}
      />

      <Modal
        title={editing ? t('projectMemory.modalEditTitle') : t('projectMemory.modalCreateTitle')}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={saving}
        okText={t('projectMemory.save')}
        width={720}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
        >
          <Form.Item name="memory_type" label={t('projectMemory.fieldMemoryType')} rules={[{ required: true, message: t('projectMemory.ruleMemoryType') }]}>
            <Select options={memoryTypeOptions} />
          </Form.Item>
          <Form.Item name="key" label={t('projectMemory.fieldKey')} rules={[{ required: true, message: t('projectMemory.ruleKey') }]}>
            <Input maxLength={255} placeholder={t('projectMemory.keyPlaceholder')} />
          </Form.Item>
          <Form.Item name="value" label={t('projectMemory.fieldValue')} rules={[{ required: true, message: t('projectMemory.ruleValue') }]}>
            <Input.TextArea rows={3} maxLength={2000} placeholder={t('projectMemory.valuePlaceholder')} />
          </Form.Item>
          <Form.Item name="aliases" label={t('projectMemory.fieldAliases')}>
            <Select mode="tags" placeholder={t('projectMemory.aliasesPlaceholder')} />
          </Form.Item>
          <Space style={{ width: '100%' }} size={16} align="start">
            <Form.Item name="source_type" label={t('projectMemory.fieldSource')} style={{ flex: 1 }}>
              <Select options={sourceOptions} />
            </Form.Item>
            <Form.Item name="confidence" label={t('projectMemory.fieldConfidence')} style={{ width: 160 }}>
              <InputNumber min={0} max={1} step={0.05} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="status" label={t('projectMemory.fieldStatus')} style={{ width: 140 }}>
              <Select options={statusOptions} />
            </Form.Item>
          </Space>
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message={t('projectMemory.manualPriorityTitle')}
            description={t('projectMemory.manualPriorityDesc')}
          />
          <Form.Item name="remark" label={t('projectMemory.fieldRemark')}>
            <Input.TextArea rows={2} maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('projectMemory.contextModalTitle')}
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
