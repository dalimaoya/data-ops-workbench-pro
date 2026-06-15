import { useEffect, useState, useCallback } from 'react';
import {
  Card, Descriptions, Tag, Progress, Upload, Button, message, Typography, Space, Alert, Row, Col,
} from 'antd';
import { UploadOutlined, ReloadOutlined, CopyOutlined } from '@ant-design/icons';
import type { UploadProps } from 'antd';
import { fetchLicenseStatus, fetchFingerprint, importLicense, type LicenseStatus, type FingerprintInfo } from '../../api/license';

const { Title, Text, Paragraph } = Typography;

const STATE_COLOR: Record<string, string> = {
  none: 'default', active: 'success', grace: 'warning', expired: 'error', invalid: 'error',
};
const STATE_LABEL: Record<string, string> = {
  none: '未导入授权', active: '已授权', grace: '宽限期', expired: '已过期', invalid: '无效',
};

function QuotaBar({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div style={{ marginBottom: 8 }}>
      <Text>{label}：{used}{limit != null ? ` / ${limit}` : '（不限）'}</Text>
      {limit != null && <Progress percent={pct} status={used >= limit ? 'exception' : 'normal'} size="small" />}
    </div>
  );
}

export default function LicensePage() {
  const [status, setStatus] = useState<LicenseStatus | null>(null);
  const [fp, setFp] = useState<FingerprintInfo | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, f] = await Promise.all([fetchLicenseStatus(), fetchFingerprint()]);
      setStatus(s.data);
      setFp(f.data);
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '加载授权状态失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const uploadProps: UploadProps = {
    accept: '.lic,.json',
    maxCount: 1,
    showUploadList: false,
    beforeUpload: (file) => {
      if (file.size > 256 * 1024) { message.error('license 文件过大'); return Upload.LIST_IGNORE; }
      importLicense(file as unknown as File)
        .then((res) => { message.success(`导入完成：${res.data.state}`); load(); })
        .catch((err) => message.error(err?.response?.data?.detail || '导入失败'));
      return false; // manual upload
    },
  };

  const copyFp = () => {
    if (fp?.fingerprint) {
      navigator.clipboard?.writeText(fp.fingerprint);
      message.success('已复制机器指纹');
    }
  };

  const state = status?.state || 'none';

  return (
    <div>
      <Title level={4}>离线授权</Title>
      {state === 'none' && (
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="当前未导入授权，所有功能按默认策略放行（等同试用 / 激活码现状）。" />
      )}
      {(state === 'grace' || state === 'expired' || state === 'invalid') && (
        <Alert type={state === 'grace' ? 'warning' : 'error'} showIcon style={{ marginBottom: 12 }}
          message={`授权状态：${STATE_LABEL[state]}`}
          description={state === 'invalid' ? '签名/指纹校验未通过，已按"无有效授权"放行，请重新导入匹配本机的授权。'
            : state === 'grace' ? '授权已过期，处于宽限期：仍可读，但禁止新建项目/用户。'
            : '授权已超出宽限期：受限模块不可用，请尽快续期。'} />
      )}

      <Row gutter={12}>
        <Col span={14}>
          <Card size="small" title="授权状态" loading={loading}
            extra={<Button size="small" icon={<ReloadOutlined />} onClick={load}>刷新</Button>}>
            {status && (
              <>
                <Descriptions size="small" column={1} bordered>
                  <Descriptions.Item label="状态"><Tag color={STATE_COLOR[state]}>{STATE_LABEL[state]}</Tag></Descriptions.Item>
                  <Descriptions.Item label="授权号">{status.license_no || '-'}</Descriptions.Item>
                  <Descriptions.Item label="到期">{status.expires_at ? new Date(status.expires_at).toLocaleString('zh-CN') : '永久 / 无'}</Descriptions.Item>
                  {status.grace_until && <Descriptions.Item label="宽限至">{new Date(status.grace_until).toLocaleString('zh-CN')}</Descriptions.Item>}
                  <Descriptions.Item label="指纹匹配">
                    {status.fingerprint_match == null ? '-' : status.fingerprint_match ? <Tag color="success">匹配</Tag> : <Tag color="error">不符</Tag>}
                  </Descriptions.Item>
                  <Descriptions.Item label="模块">{status.modules.length ? status.modules.join('、') : '-'}</Descriptions.Item>
                  <Descriptions.Item label="插件">{status.plugin_keys.length ? status.plugin_keys.join('、') : '-'}</Descriptions.Item>
                </Descriptions>
                <div style={{ marginTop: 12 }}>
                  <QuotaBar label="项目数" used={status.quota.projects.used} limit={status.quota.projects.limit} />
                  <QuotaBar label="用户数" used={status.quota.users.used} limit={status.quota.users.limit} />
                </div>
              </>
            )}
          </Card>
        </Col>
        <Col span={10}>
          <Card size="small" title="导入授权" style={{ marginBottom: 12 }}>
            <Upload {...uploadProps}>
              <Button icon={<UploadOutlined />} type="primary">导入 license 文件</Button>
            </Upload>
            <Paragraph type="secondary" style={{ marginTop: 8, fontSize: 12 }}>
              支持 .lic / .json 离线授权文件，导入后立即生效（无需重启）。
            </Paragraph>
          </Card>
          <Card size="small" title="本机指纹" loading={loading}>
            {fp && (
              <Space direction="vertical" style={{ width: '100%' }}>
                <Text code copyable={{ text: fp.fingerprint }} style={{ wordBreak: 'break-all', fontSize: 12 }}>{fp.fingerprint}</Text>
                <Button size="small" icon={<CopyOutlined />} onClick={copyFp}>复制指纹</Button>
                <Text type="secondary" style={{ fontSize: 12 }}>将此指纹提供给授权方，以签发绑定本机的 License（{fp.algorithm}）。</Text>
              </Space>
            )}
          </Card>
        </Col>
      </Row>
    </div>
  );
}
