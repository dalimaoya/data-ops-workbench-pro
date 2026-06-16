import { useEffect, useState, useCallback } from 'react';
import {
  Card, Descriptions, Tag, Progress, Upload, Button, message, Typography, Space, Alert, Row, Col,
} from 'antd';
import { UploadOutlined, ReloadOutlined, CopyOutlined } from '@ant-design/icons';
import type { UploadProps } from 'antd';
import { useTranslation } from 'react-i18next';
import { fetchLicenseStatus, fetchFingerprint, importLicense, type LicenseStatus, type FingerprintInfo } from '../../api/license';

const { Title, Text, Paragraph } = Typography;

const STATE_COLOR: Record<string, string> = {
  none: 'default', active: 'success', grace: 'warning', expired: 'error', invalid: 'error',
};
const STATE_LABEL: Record<string, string> = {
  none: 'license.stateNone', active: 'license.stateActive', grace: 'license.stateGrace', expired: 'license.stateExpired', invalid: 'license.stateInvalid',
};

function QuotaBar({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const { t } = useTranslation();
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div style={{ marginBottom: 8 }}>
      <Text>{label}{t('license.quotaSep')}{used}{limit != null ? ` / ${limit}` : t('license.unlimited')}</Text>
      {limit != null && <Progress percent={pct} status={used >= limit ? 'exception' : 'normal'} size="small" />}
    </div>
  );
}

export default function LicensePage() {
  const { t } = useTranslation();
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
      message.error(err?.response?.data?.detail || t('license.loadStatusFailed'));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => { load(); }, [load]);

  const uploadProps: UploadProps = {
    accept: '.lic,.json',
    maxCount: 1,
    showUploadList: false,
    beforeUpload: (file) => {
      if (file.size > 256 * 1024) { message.error(t('license.fileTooLarge')); return Upload.LIST_IGNORE; }
      importLicense(file as unknown as File)
        .then((res) => { message.success(t('license.importDone', { state: res.data.state })); load(); })
        .catch((err) => message.error(err?.response?.data?.detail || t('license.importFailed')));
      return false; // manual upload
    },
  };

  const copyFp = () => {
    if (fp?.fingerprint) {
      navigator.clipboard?.writeText(fp.fingerprint);
      message.success(t('license.fingerprintCopied'));
    }
  };

  const state = status?.state || 'none';

  return (
    <div>
      <Title level={4}>{t('license.pageTitle')}</Title>
      {state === 'none' && (
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={t('license.noneAlert')} />
      )}
      {(state === 'grace' || state === 'expired' || state === 'invalid') && (
        <Alert type={state === 'grace' ? 'warning' : 'error'} showIcon style={{ marginBottom: 12 }}
          message={t('license.statusAlertMessage', { status: t(STATE_LABEL[state]) })}
          description={state === 'invalid' ? t('license.invalidDesc')
            : state === 'grace' ? t('license.graceDesc')
            : t('license.expiredDesc')} />
      )}

      <Row gutter={12}>
        <Col span={14}>
          <Card size="small" title={t('license.statusTitle')} loading={loading}
            extra={<Button size="small" icon={<ReloadOutlined />} onClick={load}>{t('license.refresh')}</Button>}>
            {status && (
              <>
                <Descriptions size="small" column={1} bordered>
                  <Descriptions.Item label={t('license.fieldState')}><Tag color={STATE_COLOR[state]}>{t(STATE_LABEL[state])}</Tag></Descriptions.Item>
                  <Descriptions.Item label={t('license.fieldLicenseNo')}>{status.license_no || '-'}</Descriptions.Item>
                  <Descriptions.Item label={t('license.fieldExpires')}>{status.expires_at ? new Date(status.expires_at).toLocaleString('zh-CN') : t('license.permanentOrNone')}</Descriptions.Item>
                  {status.grace_until && <Descriptions.Item label={t('license.fieldGraceUntil')}>{new Date(status.grace_until).toLocaleString('zh-CN')}</Descriptions.Item>}
                  <Descriptions.Item label={t('license.fieldFingerprintMatch')}>
                    {status.fingerprint_match == null ? '-' : status.fingerprint_match ? <Tag color="success">{t('license.matched')}</Tag> : <Tag color="error">{t('license.mismatched')}</Tag>}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('license.fieldModules')}>{status.modules.length ? status.modules.join(t('license.listSep')) : '-'}</Descriptions.Item>
                  <Descriptions.Item label={t('license.fieldPlugins')}>{status.plugin_keys.length ? status.plugin_keys.join(t('license.listSep')) : '-'}</Descriptions.Item>
                </Descriptions>
                <div style={{ marginTop: 12 }}>
                  <QuotaBar label={t('license.quotaProjects')} used={status.quota.projects.used} limit={status.quota.projects.limit} />
                  <QuotaBar label={t('license.quotaUsers')} used={status.quota.users.used} limit={status.quota.users.limit} />
                </div>
              </>
            )}
          </Card>
        </Col>
        <Col span={10}>
          <Card size="small" title={t('license.importTitle')} style={{ marginBottom: 12 }}>
            <Upload {...uploadProps}>
              <Button icon={<UploadOutlined />} type="primary">{t('license.importButton')}</Button>
            </Upload>
            <Paragraph type="secondary" style={{ marginTop: 8, fontSize: 12 }}>
              {t('license.importHint')}
            </Paragraph>
          </Card>
          <Card size="small" title={t('license.fingerprintTitle')} loading={loading}>
            {fp && (
              <Space direction="vertical" style={{ width: '100%' }}>
                <Text code copyable={{ text: fp.fingerprint }} style={{ wordBreak: 'break-all', fontSize: 12 }}>{fp.fingerprint}</Text>
                <Button size="small" icon={<CopyOutlined />} onClick={copyFp}>{t('license.copyFingerprint')}</Button>
                <Text type="secondary" style={{ fontSize: 12 }}>{t('license.fingerprintHint', { algorithm: fp.algorithm })}</Text>
              </Space>
            )}
          </Card>
        </Col>
      </Row>
    </div>
  );
}
