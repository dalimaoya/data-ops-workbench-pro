import { useEffect, useState } from 'react';
import { Card, Form, Input, Button, App, Typography, Space } from 'antd';
import { useNavigate } from 'react-router-dom';
import { client } from '../api/client';
import { useAuth } from '../context/AuthContext';

export default function LoginPage() {
  const { message } = App.useApp();
  const { login } = useAuth();
  const navigate = useNavigate();
  const [form] = Form.useForm();
  const [captcha, setCaptcha] = useState<{ id: string; image: string } | null>(null);
  const [loading, setLoading] = useState(false);

  // 后端返回裸 base64 PNG(无 data: 前缀),<img> 需补成 data URI 才能渲染。
  const toImgSrc = (img?: string): string =>
    !img ? '' : img.startsWith('data:') ? img : `data:image/png;base64,${img}`;

  const loadCaptcha = () => {
    client.get('/auth/captcha')
      .then((r) => setCaptcha({ id: r.data.captcha_id, image: toImgSrc(r.data.image) }))
      .catch(() => setCaptcha(null));
  };
  useEffect(loadCaptcha, []);

  const submit = () => {
    form.validateFields().then((v) => {
      setLoading(true);
      client.post('/auth/login', { username: v.username, password: v.password, captcha_id: captcha?.id, captcha_code: v.captcha })
        .then((r) => {
          login(r.data.token, { username: r.data.username, role: r.data.role, display_name: r.data.display_name });
          message.success('登录成功');
          navigate('/');
        })
        .catch((e) => { message.error(e.response?.data?.detail ?? '登录失败'); loadCaptcha(); })
        .finally(() => setLoading(false));
    });
  };

  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#f0f2f5' }}>
      <Card style={{ width: 384 }}>
        <Space orientation="vertical" size={2} style={{ width: '100%', marginBottom: 18 }}>
          <Space size={10}>
            <div style={{ width: 30, height: 30, borderRadius: 7, background: '#3b5bdb', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 600 }}>填</div>
            <Typography.Title level={4} style={{ margin: 0 }}>数据填报控制台</Typography.Title>
          </Space>
          <Typography.Text type="secondary">登录以接入真实后端</Typography.Text>
        </Space>
        <Form form={form} layout="vertical" initialValues={{ username: 'admin' }} onFinish={submit}>
          <Form.Item name="username" label="用户名" rules={[{ required: true, message: '请输入用户名' }]}><Input size="large" /></Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true, message: '请输入密码' }]}><Input.Password size="large" /></Form.Item>
          <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
            <Form.Item name="captcha" label="验证码" rules={[{ required: true, message: '请输入验证码' }]} style={{ flex: 1 }}>
              <Input size="large" placeholder="图形验证码" />
            </Form.Item>
            <div style={{ marginTop: 30 }}>
              {captcha?.image
                ? <img src={captcha.image} alt="验证码" onClick={loadCaptcha} style={{ height: 40, border: '1px solid #eee', borderRadius: 6, cursor: 'pointer' }} />
                : <Button onClick={loadCaptcha} style={{ height: 40 }}>获取验证码</Button>}
            </div>
          </div>
          <Button type="primary" htmlType="submit" loading={loading} block size="large" style={{ marginTop: 4 }}>登录</Button>
        </Form>
      </Card>
    </div>
  );
}
