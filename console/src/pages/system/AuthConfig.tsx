import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  Card, Space, Typography, App, Skeleton, Alert, Button, Form, Input, Switch, Select,
  Row, Col, Tag, Radio, Divider, Popconfirm,
} from 'antd';
import { SafetyCertificateOutlined, ApiOutlined } from '@ant-design/icons';
import {
  fetchLdapConfig, saveLdapConfig, fetchOAuthConfigs, saveOAuthConfig, deleteOAuthConfig, fetchRoles,
} from '../../api';
import type { LdapConfigData, OAuthConfigData, RoleItem } from '../../api/types';
import { useAuth } from '../../context/AuthContext';

const PROVIDERS: { key: string; label: string }[] = [
  { key: 'oidc', label: '通用 OIDC / Keycloak' },
  { key: 'dingtalk', label: '钉钉' },
  { key: 'wecom', label: '企业微信' },
  { key: 'feishu', label: '飞书' },
];

const OAUTH_DEFAULTS: OAuthConfigData = {
  provider: 'oidc', enabled: false, authorize_url: '', token_url: '', userinfo_url: '',
  client_id: '', client_secret: '', scope: 'openid profile', token_field: 'access_token',
  id_field: 'sub', username_field: 'preferred_username', display_name_field: 'name',
  email_field: 'email', department_field: 'department', allowed_redirect_uris: [], default_role: 'viewer',
};

// 认证/身份源配置(P3 增量2):超管在此配 LDAP/AD 与 OAuth(钉钉/企微/飞书/OIDC)。
// 密钥读不回明文(显示"已配置/未配置"),保存时留空=保留原密钥。鉴权权威在后端,前端只读 role 做只读提示。
export default function AuthConfig() {
  const { message } = App.useApp();
  const { user } = useAuth();
  const isSuperadmin = user?.role === 'superadmin';

  const [ldap, setLdap] = useState<LdapConfigData | null>(null);
  const [oauths, setOauths] = useState<OAuthConfigData[] | null>(null);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [provider, setProvider] = useState('oidc');
  const [savingLdap, setSavingLdap] = useState(false);
  const [savingOauth, setSavingOauth] = useState(false);
  const [ldapForm] = Form.useForm();
  const [oauthForm] = Form.useForm();

  const load = () => {
    setLdap(null); setOauths(null);
    Promise.all([fetchLdapConfig(), fetchOAuthConfigs(), fetchRoles()])
      .then(([l, o, r]) => { setLdap(l); setOauths(o); setRoles(r); })
      .catch((e) => message.error(errText(e)));
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (ldap) ldapForm.setFieldsValue(ldap); }, [ldap, ldapForm]);

  const currentOauth = useMemo<OAuthConfigData>(() => {
    const found = (oauths ?? []).find((c) => c.provider === provider);
    return found ? { ...OAUTH_DEFAULTS, ...found } : { ...OAUTH_DEFAULTS, provider };
  }, [oauths, provider]);
  useEffect(() => { if (oauths) oauthForm.setFieldsValue(currentOauth); }, [currentOauth, oauths, oauthForm]);

  const roleOptions = useMemo(
    () => roles.filter((r) => r.role_key !== 'superadmin').map((r) => ({ label: `${r.name}（${r.role_key}）`, value: r.role_key })),
    [roles],
  );
  const configuredProviders = useMemo(() => new Set((oauths ?? []).map((c) => c.provider)), [oauths]);

  const onSaveLdap = async () => {
    let v: LdapConfigData;
    try { v = await ldapForm.validateFields(); } catch { return; }
    setSavingLdap(true);
    try {
      const saved = await saveLdapConfig(v);
      setLdap(saved);
      message.success('LDAP 配置已保存');
    } catch (e) { message.error(errText(e)); } finally { setSavingLdap(false); }
  };

  const onSaveOauth = async () => {
    let v: OAuthConfigData;
    try { v = await oauthForm.validateFields(); } catch { return; }
    setSavingOauth(true);
    try {
      await saveOAuthConfig(provider, { ...v, provider });
      const list = await fetchOAuthConfigs();
      setOauths(list);
      message.success(`${PROVIDERS.find((p) => p.key === provider)?.label} 配置已保存`);
    } catch (e) { message.error(errText(e)); } finally { setSavingOauth(false); }
  };

  const onDeleteOauth = async () => {
    try {
      await deleteOAuthConfig(provider);
      setOauths(await fetchOAuthConfigs());
      oauthForm.setFieldsValue({ ...OAUTH_DEFAULTS, provider });
      message.success('已删除该 OA 配置');
    } catch (e) { message.error(errText(e)); }
  };

  if (!ldap || !oauths) return <Card><Skeleton active /></Card>;

  const text = (name: string, label: string, opts: { required?: boolean; placeholder?: string } = {}) => (
    <Col span={12}>
      <Form.Item name={name} label={label} rules={opts.required ? [{ required: true, message: `请填写${label}` }] : []}>
        <Input placeholder={opts.placeholder} />
      </Form.Item>
    </Col>
  );

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {!isSuperadmin && <Alert type="warning" showIcon title="只读" description="认证配置仅超级管理员可修改,当前账号为只读浏览。" />}
      <Alert type="info" showIcon
        description="此处配置外部身份源。启用后,用户登录时经对应身份源认证,首次登录按设定的默认角色自动建本地账号(管理员域会被自动降为查看者)。密钥保存后不再回显,留空表示保持不变。"
      />

      {/* ── LDAP / AD ── */}
      <Card title={<Space><SafetyCertificateOutlined />LDAP / AD(内网域账号)</Space>} size="small">
        <Form form={ldapForm} layout="vertical" disabled={!isSuperadmin}>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="enabled" label="启用 LDAP 登录" valuePropName="checked"><Switch /></Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="use_ssl" label="使用 LDAPS(SSL)" valuePropName="checked"><Switch /></Form.Item>
            </Col>
            {text('server_uri', '服务器地址', { required: true, placeholder: 'ldap://10.0.0.1:389 或 ldaps://...:636' })}
            {text('bind_dn', '服务账号 DN', { placeholder: 'cn=svc,dc=corp,dc=com' })}
            <Col span={12}>
              <Form.Item name="bind_password" label={<Space size={6}>服务账号密码{ldap.bind_password_set ? <Tag color="green">已配置</Tag> : <Tag>未配置</Tag>}</Space>}>
                <Input.Password placeholder="留空保持不变" autoComplete="new-password" />
              </Form.Item>
            </Col>
            {text('user_search_base', '用户搜索基 DN', { required: true, placeholder: 'ou=users,dc=corp,dc=com' })}
            {text('user_filter', '用户过滤器(须含 {username})', { required: true, placeholder: '(sAMAccountName={username}) 或 (uid={username})' })}
            {text('id_attr', '稳定 ID 属性', { placeholder: 'distinguishedName / objectGUID / entryUUID' })}
            {text('attr_username', '用户名属性', { placeholder: 'sAMAccountName / uid' })}
            {text('attr_display_name', '显示名属性', { placeholder: 'displayName / cn' })}
            {text('attr_email', '邮箱属性', { placeholder: 'mail' })}
            {text('attr_department', '部门属性', { placeholder: 'department' })}
            <Col span={12}>
              <Form.Item name="default_role" label="首次登录默认角色" tooltip="外部账号首次登录自动建号时的角色;管理员域会被钳为查看者">
                <Select options={roleOptions} showSearch optionFilterProp="label" />
              </Form.Item>
            </Col>
          </Row>
          <Button type="primary" loading={savingLdap} disabled={!isSuperadmin} onClick={onSaveLdap}>保存 LDAP 配置</Button>
        </Form>
      </Card>

      {/* ── OAuth / OIDC ── */}
      <Card title={<Space><ApiOutlined />OAuth / OIDC(钉钉 / 企微 / 飞书 / 客户 IdP)</Space>} size="small">
        <Radio.Group value={provider} onChange={(e) => setProvider(e.target.value)} optionType="button" buttonStyle="solid" style={{ marginBottom: 12 }}>
          {PROVIDERS.map((p) => (
            <Radio.Button key={p.key} value={p.key}>{p.label}{configuredProviders.has(p.key) ? ' ●' : ''}</Radio.Button>
          ))}
        </Radio.Group>
        <Form form={oauthForm} layout="vertical" disabled={!isSuperadmin}>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="enabled" label="启用该 OA 登录" valuePropName="checked"><Switch /></Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="default_role" label="首次登录默认角色">
                <Select options={roleOptions} showSearch optionFilterProp="label" />
              </Form.Item>
            </Col>
            {text('authorize_url', '授权地址 authorize_url', { required: true })}
            {text('token_url', '换 token 地址 token_url', { required: true })}
            {text('userinfo_url', '用户信息地址 userinfo_url', { required: true })}
            {text('client_id', 'Client ID / AppKey / CorpID', { required: true })}
            <Col span={12}>
              <Form.Item name="client_secret" label={<Space size={6}>Client Secret{currentOauth.client_secret_set ? <Tag color="green">已配置</Tag> : <Tag>未配置</Tag>}</Space>}>
                <Input.Password placeholder="留空保持不变" autoComplete="new-password" />
              </Form.Item>
            </Col>
            {text('scope', 'scope')}
            <Col span={24}>
              <Form.Item name="allowed_redirect_uris" label="回调地址白名单(精确匹配,启用前必填)" tooltip="防授权码被引导到攻击者站点;只有列出的回调地址会被接受">
                <Select mode="tags" tokenSeparators={[',', ' ']} placeholder="回车添加,如 https://你的域名/oauth/callback" />
              </Form.Item>
            </Col>
            <Divider titlePlacement="start" style={{ margin: '4px 0 12px' }}><Typography.Text type="secondary" style={{ fontSize: 12 }}>用户信息字段映射(按上游返回字段名填)</Typography.Text></Divider>
            {text('token_field', 'token 字段', { placeholder: 'access_token(钉钉 v1.0 为 accessToken)' })}
            {text('id_field', '稳定 ID 字段', { placeholder: 'sub / unionId / open_id' })}
            {text('username_field', '用户名字段')}
            {text('display_name_field', '显示名字段')}
            {text('email_field', '邮箱字段')}
            {text('department_field', '部门字段')}
          </Row>
          <Space>
            <Button type="primary" loading={savingOauth} disabled={!isSuperadmin} onClick={onSaveOauth}>保存配置</Button>
            {configuredProviders.has(provider) && (
              <Popconfirm title="删除该 OA 配置?" okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={onDeleteOauth} disabled={!isSuperadmin}>
                <Button danger disabled={!isSuperadmin}>删除</Button>
              </Popconfirm>
            )}
          </Space>
        </Form>
      </Card>
    </Space>
  );
}
