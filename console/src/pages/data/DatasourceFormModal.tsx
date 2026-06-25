import { errText } from '../../utils/err';
import { useEffect, useState } from 'react';
import { Modal, Form, Input, Select, InputNumber, Row, Col, Button, Tag, Space, Switch, App } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { useProject } from '../../context/ProjectContext';
import { createDatasource, updateDatasource, testDatasourceConnection } from '../../api';
import type { Datasource, DatasourceInput } from '../../api/types';


const DB_TYPES = [
  { value: 'mysql', label: 'MySQL', port: 3306 },
  { value: 'postgresql', label: 'PostgreSQL', port: 5432 },
  { value: 'sqlserver', label: 'SQL Server', port: 1433 },
  { value: 'oracle', label: 'Oracle', port: 1521 },
  { value: 'dm', label: '达梦', port: 5236 },
  { value: 'kingbase', label: '金仓', port: 54321 },
  { value: 'sqlite', label: 'SQLite', port: 0 },
];
const SCHEMA_DBS = new Set(['postgresql', 'oracle', 'dm', 'kingbase']);

interface Props {
  open: boolean;
  editing: Datasource | null;
  onClose: () => void;
  onSave: (ds: Datasource) => void;
}

export default function DatasourceFormModal({ open, editing, onClose, onSave }: Props) {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const [form] = Form.useForm();
  const [dbType, setDbType] = useState('mysql');
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<'success' | 'fail' | null>(null);

  // 表单值 → 后端载荷(sqlite 无主机/账号)。
  const toPayload = (v: any): DatasourceInput => ({
    datasource_name: v.datasource_name,
    db_type: v.db_type,
    host: v.host ?? '',
    port: v.port ?? 0,
    database_name: v.database_name,
    schema_name: v.schema_name,
    username: v.username ?? '',
    password: v.password ?? '',
    status: v.status ?? 'enabled',
    remark: v.remark,
    ssh_enabled: v.ssh_enabled ? 1 : 0,
    ssh_host: v.ssh_host,
    ssh_port: v.ssh_port,
    ssh_username: v.ssh_username,
    ssh_password: v.ssh_password,
    ssh_private_key: v.ssh_private_key,
  });

  useEffect(() => {
    if (open) {
      setTestResult(null);
      if (editing) {
        form.setFieldsValue({ ...editing, ssh_enabled: !!editing.ssh_enabled });
        setDbType(editing.db_type);
      } else {
        form.resetFields();
        form.setFieldsValue({ db_type: 'mysql', port: 3306, status: 'enabled' });
        setDbType('mysql');
      }
    }
  }, [open, editing, form]);

  const onTypeChange = (v: string) => {
    setDbType(v);
    const def = DB_TYPES.find((t) => t.value === v);
    if (def) form.setFieldValue('port', def.port);
    setTestResult(null);
  };

  const test = async () => {
    const v = form.getFieldsValue();
    if (dbType !== 'sqlite' && (!v.host || !v.database_name)) { message.warning('请先填写主机和库名'); return; }
    setTesting(true); setTestResult(null);
    try {
      const r = await testDatasourceConnection(toPayload(v));
      setTestResult(r.success ? 'success' : 'fail');
      r.success ? message.success(r.message || '连接成功') : message.error(r.message || '连接失败');
    } catch (e) {
      setTestResult('fail');
      message.error(errText(e));
    } finally {
      setTesting(false);
    }
  };

  const save = () => {
    form.validateFields().then(async (v) => {
      setSaving(true);
      try {
        const payload = toPayload(v);
        const ds: Datasource = editing
          ? await updateDatasource(editing.id, payload)
          : await createDatasource(currentProjectId!, payload);
        // create/update 不回带 online;沿用本次测连接的结论或原值。
        onSave({ ...ds, online: testResult ? testResult === 'success' : editing?.online ?? ds.online });
        message.success(editing ? '已保存' : '已新建数据源');
        onClose();
      } catch (e) {
        message.error(errText(e));
      } finally {
        setSaving(false);
      }
    });
  };

  return (
    <Modal title={editing ? '编辑数据源' : '新建数据源'} open={open} onCancel={onClose} onOk={save} confirmLoading={saving} okText="保存" cancelText="取消" width={620} destroyOnHidden>
      <Form form={form} layout="vertical" style={{ marginTop: 12 }}>
        <Row gutter={16}>
          <Col span={14}>
            <Form.Item label="数据源名称" name="datasource_name" rules={[{ required: true, message: '请输入名称' }]}>
              <Input placeholder="如:十三师 MySQL" />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item label="类型" name="db_type" rules={[{ required: true }]}>
              <Select options={DB_TYPES.map((t) => ({ value: t.value, label: t.label }))} onChange={onTypeChange} />
            </Form.Item>
          </Col>
        </Row>
        {dbType !== 'sqlite' && (
          <Row gutter={16}>
            <Col span={14}>
              <Form.Item label="主机" name="host" rules={[{ required: true, message: '请输入主机' }]}>
                <Input placeholder="IP 或域名" />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item label="端口" name="port"><InputNumber style={{ width: '100%' }} min={0} max={65535} /></Form.Item>
            </Col>
          </Row>
        )}
        <Row gutter={16}>
          <Col span={SCHEMA_DBS.has(dbType) ? 12 : 24}>
            <Form.Item label={dbType === 'sqlite' ? '数据库文件路径' : '库名'} name="database_name" rules={[{ required: true, message: '请输入库名' }]}>
              <Input placeholder={dbType === 'sqlite' ? '/path/to/db.sqlite' : 'database'} />
            </Form.Item>
          </Col>
          {SCHEMA_DBS.has(dbType) && (
            <Col span={12}><Form.Item label="Schema" name="schema_name"><Input placeholder="可选,如 public" /></Form.Item></Col>
          )}
        </Row>
        {dbType !== 'sqlite' && (
          <Row gutter={16}>
            <Col span={12}><Form.Item label="用户名" name="username" rules={[{ required: true, message: '请输入用户名' }]}><Input /></Form.Item></Col>
            <Col span={12}><Form.Item label="密码" name="password"><Input.Password placeholder={editing ? '不改留空' : ''} /></Form.Item></Col>
          </Row>
        )}
        {dbType !== 'sqlite' && (
          <>
            <Form.Item label="SSH 隧道" name="ssh_enabled" valuePropName="checked" extra="库在跳板机/堡垒机后时,经 SSH 转发本地端口再连">
              <Switch checkedChildren="开" unCheckedChildren="关" />
            </Form.Item>
            <Form.Item noStyle shouldUpdate={(p, c) => p.ssh_enabled !== c.ssh_enabled}>
              {({ getFieldValue }) => getFieldValue('ssh_enabled') ? (
                <div style={{ padding: '4px 12px 1px', background: '#fafbfc', border: '1px solid #f0f0f0', borderRadius: 8, marginBottom: 16 }}>
                  <Row gutter={16}>
                    <Col span={14}><Form.Item label="跳板机主机" name="ssh_host" rules={[{ required: true, message: '请输入跳板机主机' }]}><Input placeholder="bastion IP / 域名" /></Form.Item></Col>
                    <Col span={10}><Form.Item label="SSH 端口" name="ssh_port" initialValue={22}><InputNumber style={{ width: '100%' }} min={1} max={65535} /></Form.Item></Col>
                  </Row>
                  <Row gutter={16}>
                    <Col span={12}><Form.Item label="SSH 用户名" name="ssh_username" rules={[{ required: true, message: '请输入 SSH 用户名' }]}><Input /></Form.Item></Col>
                    <Col span={12}><Form.Item label="SSH 密码" name="ssh_password"><Input.Password placeholder={editing ? '不改留空' : '密码,或用下方私钥'} /></Form.Item></Col>
                  </Row>
                  <Form.Item label="SSH 私钥(可选,优先于密码)" name="ssh_private_key">
                    <Input.TextArea rows={3} placeholder="粘贴私钥(-----BEGIN ... PRIVATE KEY-----);留空则用密码" />
                  </Form.Item>
                </div>
              ) : null}
            </Form.Item>
          </>
        )}
        <Form.Item label="备注" name="remark"><Input.TextArea rows={2} /></Form.Item>
        <Space>
          <Button icon={<ThunderboltOutlined />} loading={testing} onClick={test}>测试连接</Button>
          {testResult === 'success' && <Tag color="green">连接成功</Tag>}
          {testResult === 'fail' && <Tag color="red">连接失败</Tag>}
        </Space>
      </Form>
    </Modal>
  );
}
