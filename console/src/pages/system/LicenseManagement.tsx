import { useCallback, useEffect, useState } from 'react';
import {
  App, Alert, Button, Card, Col, Descriptions, Progress, Row, Skeleton, Space, Tag, Typography, Upload,
} from 'antd';
import { ReloadOutlined, SafetyCertificateOutlined, KeyOutlined, UploadOutlined } from '@ant-design/icons';
import type { UploadProps } from 'antd';
import { errText } from '../../utils/err';
import { fetchLicenseStatus, fetchLicenseFingerprint, importLicense } from '../../api';
import type { LicenseStatus, LicenseFingerprint, LicenseState } from '../../api/types';
import { useCapability } from '../../capability';

const STATE_COLOR: Record<LicenseState, string> = {
  none: 'default', active: 'success', grace: 'warning', expired: 'error', invalid: 'error',
};
const STATE_LABEL: Record<LicenseState, string> = {
  none: '未授权(免费版)', active: '已授权', grace: '宽限期', expired: '已过期', invalid: '无效',
};
const fmt = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '—');

function QuotaBar({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div style={{ marginBottom: 10 }}>
      <Typography.Text type="secondary" style={{ fontSize: 13 }}>
        {label}:{used}{limit != null ? ` / ${limit}` : ' / 不限'}
      </Typography.Text>
      {limit != null && <Progress percent={pct} size="small" status={used >= limit ? 'exception' : 'normal'} />}
    </div>
  );
}

// 离线授权管理页(P6):机器码抄送 → 发证方铸证 → 上传 .lic 激活。
// 软绑定(sha256(install_uuid),随平台备份恢复);无 license 时按 LICENSE_MODE 跑(默认全功能)。
export default function LicenseManagement() {
  const { message } = App.useApp();
  const { refresh: refreshCaps } = useCapability();
  const [status, setStatus] = useState<LicenseStatus | null>(null);
  const [fp, setFp] = useState<LicenseFingerprint | null>(null);
  const [loading, setLoading] = useState(true);
  const [importing, setImporting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, f] = await Promise.all([fetchLicenseStatus(), fetchLicenseFingerprint()]);
      setStatus(s);
      setFp(f);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { void load(); }, [load]);

  const uploadProps: UploadProps = {
    accept: '.lic,.json',
    maxCount: 1,
    showUploadList: false,
    beforeUpload: (file) => {
      if (file.size > 256 * 1024) { message.error('文件过大(>256KB),请确认是 license 文件'); return Upload.LIST_IGNORE; }
      setImporting(true);
      importLicense(file as unknown as File)
        .then((res) => {
          message.success(`导入成功:状态=${res.state}${res.fingerprint_match ? '' : '(机器码不匹配,按免费版运行)'}`);
          void load();
          refreshCaps(); // license 模块变化 → 让全站能力门禁立即反映
        })
        .catch((e) => message.error(errText(e)))
        .finally(() => setImporting(false));
      return false; // 手动上传
    },
  };

  const state: LicenseState = status?.state ?? 'none';

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {state === 'none' && (
        <Alert type="info" showIcon title="当前未导入授权文件"
          description="按当前部署模式运行(默认 legacy_open:全功能)。如需启用模块付费/容量限制,请导入授权文件。" />
      )}
      {state === 'grace' && (
        <Alert type="warning" showIcon title="授权已到期,处于宽限期"
          description={`宽限期至 ${fmt(status?.grace_until ?? null)},读写仍可继续,请尽快续期。`} />
      )}
      {state === 'expired' && (
        <Alert type="error" showIcon title="授权已过期" description="付费功能已停用,降级为免费档;请导入新的授权文件。" />
      )}
      {state === 'invalid' && (
        <Alert type="error" showIcon title="授权文件无效(签名/产品/机器码不符)"
          description="当前按免费档运行(不会锁死)。请用下方机器码联系发证方重新签发。" />
      )}
      {status?.stage === 'TRIAL' && (state === 'active' || state === 'grace') && (
        <Alert type="info" showIcon title="试用版授权"
          description={`试用期${status.expires_at ? `至 ${fmt(status.expires_at)}` : '中'},到期后将降级为免费档。`} />
      )}

      <Row gutter={16}>
        <Col xs={24} lg={14}>
          <Card size="small" loading={loading}
            title={<Space><SafetyCertificateOutlined />授权状态</Space>}
            extra={<Button size="small" icon={<ReloadOutlined />} onClick={load}>刷新</Button>}>
            {status && (
              <>
                <Descriptions size="small" column={1} bordered>
                  <Descriptions.Item label="状态">
                    <Space size={6}>
                      <Tag color={STATE_COLOR[state]}>{STATE_LABEL[state]}</Tag>
                      {status.stage === 'TRIAL' && <Tag color="purple">试用版</Tag>}
                    </Space>
                  </Descriptions.Item>
                  <Descriptions.Item label="授权编号">{status.license_no || '—'}</Descriptions.Item>
                  <Descriptions.Item label="签发时间">{fmt(status.issued_at)}</Descriptions.Item>
                  <Descriptions.Item label="到期时间">{status.expires_at ? fmt(status.expires_at) : '永久'}</Descriptions.Item>
                  {status.grace_until && <Descriptions.Item label="宽限至">{fmt(status.grace_until)}</Descriptions.Item>}
                  <Descriptions.Item label="机器码匹配">
                    {status.fingerprint_match == null ? '—'
                      : status.fingerprint_match ? <Tag color="success">匹配</Tag> : <Tag color="error">不匹配</Tag>}
                  </Descriptions.Item>
                  <Descriptions.Item label="授权模块">
                    {status.modules.length ? <Space size={[4, 4]} wrap>{status.modules.map((m) => <Tag key={m} color="blue">{m}</Tag>)}</Space> : '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="授权插件">
                    {status.plugin_keys.length ? <Space size={[4, 4]} wrap>{status.plugin_keys.map((p) => <Tag key={p}>{p}</Tag>)}</Space> : '—'}
                  </Descriptions.Item>
                </Descriptions>
                <div style={{ marginTop: 14 }}>
                  <QuotaBar label="项目数" used={status.quota.projects.used} limit={status.quota.projects.limit} />
                  <QuotaBar label="用户/席位" used={status.quota.users.used} limit={status.quota.users.limit} />
                </div>
              </>
            )}
          </Card>
        </Col>

        <Col xs={24} lg={10}>
          <Card size="small" title={<Space><UploadOutlined />导入授权</Space>} style={{ marginBottom: 16 }}>
            <Upload {...uploadProps}>
              <Button type="primary" icon={<UploadOutlined />} loading={importing}>上传 license 文件(.lic / .json)</Button>
            </Upload>
            <Typography.Paragraph type="secondary" style={{ marginTop: 10, fontSize: 12, marginBottom: 0 }}>
              把右下方机器码发给发证方,获取签名的 .lic 文件后上传即可激活。离线、无需联网。
            </Typography.Paragraph>
          </Card>

          <Card size="small" loading={loading} title={<Space><KeyOutlined />本机机器码</Space>}>
            {fp && (
              <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                <Typography.Text copyable={{ text: fp.fingerprint }} code style={{ wordBreak: 'break-all', fontSize: 12 }}>
                  {fp.fingerprint}
                </Typography.Text>
                <Descriptions size="small" column={1}>
                  <Descriptions.Item label="算法">{fp.algorithm}</Descriptions.Item>
                  <Descriptions.Item label="主机名">{fp.hostname}</Descriptions.Item>
                </Descriptions>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  软绑定:随平台备份可恢复;复制 data 目录会克隆此码。把此码抄送发证方用于签发。
                </Typography.Text>
              </Space>
            )}
            {!fp && !loading && <Skeleton active paragraph={{ rows: 2 }} />}
          </Card>
        </Col>
      </Row>
    </Space>
  );
}
