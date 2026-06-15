import { useEffect, useMemo, useState } from 'react';
import {
  Button, Card, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, message,
} from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import PageHeader from '../../components/PageHeader';
import PageToolbar from '../../components/PageToolbar';
import ProjectScopeSelector from '../../components/ProjectScopeSelector';
import { useProjectContext } from '../../context/ProjectContext';
import { listUsers, type UserItem } from '../../api/users';
import {
  deleteProjectFolderPermission,
  listProjectFolderPermissions,
  listProjectPermissionActions,
  saveProjectFolderPermission,
  updateProjectFolderPermission,
  type ProjectFolderPermission,
} from '../../api/projects';
import { createTableLocale, renderTableTime, tableScroll } from '../../utils/tableUi';

const PROJECT_SCOPE_VALUE = '__project__';

export default function ProjectPermissionsPage() {
  const { t } = useTranslation();
  const {
    projectId,
    folderId,
    folders,
    setProjectScope,
  } = useProjectContext();

  const [permissions, setPermissions] = useState<ProjectFolderPermission[]>([]);
  const [users, setUsers] = useState<UserItem[]>([]);
  const [actions, setActions] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ProjectFolderPermission | null>(null);
  const [subjectType, setSubjectType] = useState<'user' | 'role'>('user');
  const [form] = Form.useForm();

  const folderById = useMemo(
    () => new Map(folders.map(folder => [folder.id, folder])),
    [folders],
  );

  const actionLabels: Record<string, string> = useMemo(() => ({
    view: t('projectPermissions.actionView'),
    export: t('projectPermissions.actionExport'),
    import: t('projectPermissions.actionImport'),
    edit: t('projectPermissions.actionEdit'),
    writeback: t('projectPermissions.actionWriteback'),
    rollback: t('projectPermissions.actionRollback'),
    restore_scene: t('projectPermissions.actionRestoreScene'),
    manage_memory: t('projectPermissions.actionManageMemory'),
    manage_permission: t('projectPermissions.actionManagePermission'),
    fill: t('projectPermissions.actionFill'),
    submit: t('projectPermissions.actionSubmit'),
    approve: t('projectPermissions.actionApprove'),
    manage_form: t('projectPermissions.actionManageForm'),
  }), [t]);

  const roleOptions = useMemo(() => [
    { label: t('role.operator'), value: 'operator' },
    { label: t('role.viewer'), value: 'viewer' },
  ], [t]);

  const userOptions = useMemo(() => users.map(user => ({
    label: `${user.display_name || user.username}（${user.username} / ${t(`role.${user.role}`, user.role)}）`,
    value: String(user.id),
  })), [t, users]);

  const folderOptions = useMemo(() => [
    { label: t('projectPermissions.projectScope'), value: PROJECT_SCOPE_VALUE },
    ...folders.map(folder => ({
      label: folder.path === '/' ? folder.folder_name : folder.path,
      value: String(folder.id),
    })),
  ], [folders, t]);

  const actionOptions = useMemo(() => actions.map(action => ({
    label: actionLabels[action] || action,
    value: action,
  })), [actionLabels, actions]);

  const fetchPermissions = async () => {
    if (!projectId) return;
    setLoading(true);
    try {
      const res = await listProjectFolderPermissions(projectId, {
        folder_id: folderId,
        include_project_scope: true,
      });
      setPermissions(res.data.items || []);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('projectPermissions.loadFailed'));
    } finally {
      setLoading(false);
    }
  };

  const fetchMeta = async () => {
    if (!projectId) return;
    try {
      const [userRes, actionRes] = await Promise.all([
        listUsers(),
        listProjectPermissionActions(projectId),
      ]);
      setUsers(userRes.data || []);
      setActions(actionRes.data.items || []);
    } catch {
      message.error(t('projectPermissions.metaLoadFailed'));
    }
  };

  useEffect(() => {
    fetchMeta();
  }, [projectId]);

  useEffect(() => {
    fetchPermissions();
  }, [projectId, folderId]);

  const openCreate = () => {
    setEditing(null);
    setSubjectType('user');
    form.setFieldsValue({
      folder_scope: folderId ? String(folderId) : PROJECT_SCOPE_VALUE,
      subject_type: 'user',
      subject_id: undefined,
      actions: ['view'],
      remark: undefined,
    });
    setModalOpen(true);
  };

  const openEdit = (record: ProjectFolderPermission) => {
    setEditing(record);
    setSubjectType(record.subject_type);
    form.setFieldsValue({
      folder_scope: record.folder_id ? String(record.folder_id) : PROJECT_SCOPE_VALUE,
      subject_type: record.subject_type,
      subject_id: record.subject_id,
      actions: record.actions,
      remark: record.remark,
    });
    setModalOpen(true);
  };

  const handleSave = async () => {
    if (!projectId) return;
    try {
      const values = await form.validateFields();
      setSaving(true);
      const folderScope = values.folder_scope === PROJECT_SCOPE_VALUE ? null : Number(values.folder_scope);
      if (editing) {
        await updateProjectFolderPermission(projectId, editing.id, {
          actions: values.actions,
          status: editing.status || 'enabled',
          remark: values.remark,
        });
        message.success(t('projectPermissions.updateSuccess'));
      } else {
        await saveProjectFolderPermission(projectId, {
          folder_id: folderScope,
          subject_type: values.subject_type,
          subject_id: values.subject_id,
          actions: values.actions,
          remark: values.remark,
        });
        message.success(t('projectPermissions.createSuccess'));
      }
      setModalOpen(false);
      form.resetFields();
      setEditing(null);
      fetchPermissions();
    } catch (err: any) {
      if (err?.response?.data?.detail) {
        message.error(err.response.data.detail);
      }
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (record: ProjectFolderPermission) => {
    if (!projectId) return;
    try {
      await deleteProjectFolderPermission(projectId, record.id);
      message.success(t('common.success'));
      fetchPermissions();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || t('common.failed'));
    }
  };

  const renderScope = (folderIdValue?: number | null) => {
    if (!folderIdValue) return <Tag color="purple">{t('projectPermissions.projectScope')}</Tag>;
    const folder = folderById.get(folderIdValue);
    return <Tag color="blue">{folder?.path === '/' ? folder.folder_name : folder?.path || `#${folderIdValue}`}</Tag>;
  };

  const renderSubject = (record: ProjectFolderPermission) => {
    if (record.subject_type === 'role') {
      return <Tag color="geekblue">{t(`role.${record.subject_id}`, record.subject_id)}</Tag>;
    }
    const user = users.find(item => String(item.id) === record.subject_id);
    return (
      <Space size={4} wrap>
        <Tag color="cyan">{user?.display_name || user?.username || `#${record.subject_id}`}</Tag>
        {user?.role && <Tag>{t(`role.${user.role}`, user.role)}</Tag>}
      </Space>
    );
  };

  const columns = [
    {
      title: t('projectPermissions.scope'),
      dataIndex: 'folder_id',
      key: 'folder_id',
      width: 220,
      render: renderScope,
    },
    {
      title: t('projectPermissions.subject'),
      key: 'subject',
      width: 220,
      render: (_: unknown, record: ProjectFolderPermission) => renderSubject(record),
    },
    {
      title: t('projectPermissions.actions'),
      dataIndex: 'actions',
      key: 'actions',
      render: (vals: string[]) => (
        <Space size={4} wrap>
          {(vals || []).map(action => (
            <Tag key={action} color={action === 'view' ? 'green' : 'blue'}>
              {actionLabels[action] || action}
            </Tag>
          ))}
        </Space>
      ),
    },
    {
      title: t('common.status'),
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (status: string) => (
        <Tag color={status === 'enabled' ? 'green' : 'default'}>
          {status === 'enabled' ? t('common.enabled') : t('common.disabled')}
        </Tag>
      ),
    },
    {
      title: t('common.updatedAt'),
      dataIndex: 'updated_at',
      key: 'updated_at',
      width: 170,
      render: renderTableTime,
    },
    {
      title: t('common.operation'),
      key: 'operation',
      width: 180,
      fixed: 'right' as const,
      render: (_: unknown, record: ProjectFolderPermission) => (
        <Space size="small">
          <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(record)}>
            {t('common.edit')}
          </Button>
          <Popconfirm
            title={t('projectPermissions.confirmDelete')}
            onConfirm={() => handleDelete(record)}
          >
            <Button size="small" danger icon={<DeleteOutlined />}>
              {t('common.delete')}
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title={t('projectPermissions.title')}
        description={t('pageIntro.projectPermissions')}
        actions={
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate} disabled={!projectId}>
            {t('projectPermissions.addPermission')}
          </Button>
        }
      />
      <Card style={{ margin: 0 }} styles={{ body: { padding: '16px 24px' } }}>
        <PageToolbar>
          <ProjectScopeSelector
            projectId={projectId}
            folderId={folderId}
            onChange={setProjectScope}
            showFolder
          />
          <Button icon={<SafetyCertificateOutlined />} onClick={fetchPermissions}>
            {t('common.refresh')}
          </Button>
        </PageToolbar>
        <Table
          dataSource={permissions}
          columns={columns}
          rowKey="id"
          loading={loading}
          pagination={false}
          scroll={tableScroll(1000)}
          locale={createTableLocale(t('common.noData'))}
          size="middle"
        />
      </Card>

      <Modal
        title={editing ? t('projectPermissions.editPermission') : t('projectPermissions.addPermission')}
        open={modalOpen}
        onOk={handleSave}
        onCancel={() => { setModalOpen(false); form.resetFields(); setEditing(null); }}
        confirmLoading={saving}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="folder_scope"
            label={t('projectPermissions.scope')}
            rules={[{ required: true, message: t('projectPermissions.scopeRequired') }]}
          >
            <Select options={folderOptions} disabled={!!editing} />
          </Form.Item>
          <Form.Item
            name="subject_type"
            label={t('projectPermissions.subjectType')}
            rules={[{ required: true }]}
          >
            <Select
              disabled={!!editing}
              options={[
                { label: t('projectPermissions.subjectUser'), value: 'user' },
                { label: t('projectPermissions.subjectRole'), value: 'role' },
              ]}
              onChange={(value) => {
                setSubjectType(value);
                form.setFieldValue('subject_id', undefined);
              }}
            />
          </Form.Item>
          <Form.Item
            name="subject_id"
            label={subjectType === 'role' ? t('projectPermissions.roleSubject') : t('projectPermissions.userSubject')}
            rules={[{ required: true, message: t('projectPermissions.subjectRequired') }]}
          >
            <Select
              showSearch
              disabled={!!editing}
              optionFilterProp="label"
              options={subjectType === 'role' ? roleOptions : userOptions}
            />
          </Form.Item>
          <Form.Item
            name="actions"
            label={t('projectPermissions.actions')}
            rules={[{ required: true, message: t('projectPermissions.actionsRequired') }]}
          >
            <Select mode="multiple" options={actionOptions} />
          </Form.Item>
          <Form.Item name="remark" label={t('common.remark')}>
            <Input.TextArea rows={3} maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
