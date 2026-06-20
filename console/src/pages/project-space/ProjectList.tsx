import { useState } from 'react';
import { Card, Row, Col, Button, Tag, Space, Typography, Modal, Form, Input, App } from 'antd';
import {
  SettingOutlined, DatabaseOutlined, TableOutlined, PlusOutlined, CrownOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { createProject, updateProject } from '../../api';
import type { Project } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

export default function ProjectList() {
  const { projects, setCurrentProjectId, refresh } = useProject();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [editing, setEditing] = useState<Project | null>(null); // null=未开;{id:0}=新建
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  // Modal 用 forceRender:Form 始终挂载,openXxx 里同步写值既可靠又不触发「useForm 未连接」告警。
  const openSettings = (p: Project) => {
    setEditing(p);
    form.setFieldsValue({ project_name: p.project_name, remark: p.remark });
  };
  const openCreate = () => {
    setEditing({ id: 0 } as Project);
    form.resetFields();
  };

  const submit = async () => {
    const vals = await form.validateFields().catch(() => null);
    if (!vals || !editing) return;
    setSaving(true);
    try {
      if (editing.id === 0) {
        const p = await createProject({ project_name: vals.project_name.trim(), remark: vals.remark?.trim() || undefined });
        message.success(`已新建项目「${p.project_name}」`);
      } else {
        await updateProject(editing.id, { project_name: vals.project_name.trim(), remark: vals.remark?.trim() ?? '' });
        message.success('项目已更新');
      }
      setEditing(null);
      refresh();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const jump = (p: Project, to: string) => {
    setCurrentProjectId(p.id);
    navigate(`${to}?project_id=${p.id}`);
  };

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle">
        <Typography.Text type="secondary">多项目隔离 · 默认项目可改名,可新建项目</Typography.Text>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建项目</Button>
      </Row>

      <Row gutter={[16, 16]}>
        {projects.map((p) => (
          <Col key={p.id} xs={24} sm={12} lg={8}>
            <Card
              styles={{ body: { padding: 18 } }}
              actions={[
                <span key="s" onClick={() => openSettings(p)}><SettingOutlined /> 设置</span>,
                <span key="d" onClick={() => jump(p, '/data/datasources')}><DatabaseOutlined /> 数据源</span>,
                <span key="t" onClick={() => jump(p, '/data/tables')}><TableOutlined /> 库表纳管</span>,
              ]}
            >
              <Space orientation="vertical" size={6} style={{ width: '100%' }}>
                <Space>
                  <Typography.Text strong style={{ fontSize: 16 }}>{p.project_name}</Typography.Text>
                  {p.is_default && <Tag color="blue" icon={<CrownOutlined />}>默认</Tag>}
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>{p.project_code} · {p.project_type}</Typography.Text>
                <Space size={6} wrap>
                  <Tag>负责人 {p.owner_user}</Tag>
                  <Tag color={p.status === 'enabled' ? 'green' : 'default'}>{p.status === 'enabled' ? '启用' : '停用'}</Tag>
                </Space>
                {p.remark && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{p.remark}</Typography.Text>}
              </Space>
            </Card>
          </Col>
        ))}
      </Row>

      <Modal
        title={editing?.id === 0 ? '新建项目' : '项目设置'}
        open={!!editing}
        onCancel={() => setEditing(null)}
        onOk={submit}
        confirmLoading={saving}
        okText={editing?.id === 0 ? '创建' : '保存'}
        cancelText="取消"
        forceRender
      >
        <Form form={form} layout="vertical" style={{ marginTop: 12 }}>
          <Form.Item label="项目名称" name="project_name" rules={[{ required: true, message: '请输入项目名称' }]}>
            <Input placeholder="项目名称" />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input.TextArea rows={3} placeholder="备注" />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}
