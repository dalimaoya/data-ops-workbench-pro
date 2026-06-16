import { useEffect, useState, useCallback } from 'react';
import { Result, Button, Spin } from 'antd';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { StopOutlined } from '@ant-design/icons';
import { api } from '../api/request';

interface PluginGuardProps {
  pluginId: string;
  children: React.ReactNode;
  requireLicense?: boolean;
}

interface PluginInfo {
  name: string;
  loaded: boolean;
  layer?: string;
  authorized?: boolean;
}

export default function PluginGuard({ pluginId, children, requireLicense = true }: PluginGuardProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [plugin, setPlugin] = useState<PluginInfo | null>(null);
  const [checked, setChecked] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);

  const checkPlugin = useCallback(async (retries = 2) => {
    try {
      const res = await api.get('/plugins/loaded');
      const plugins: PluginInfo[] = res.data.plugins || [];
      const found = plugins.find(p => p.name === pluginId);
      setPlugin(found || { name: pluginId, loaded: false, authorized: false });
      setCheckFailed(false);
      setChecked(true);
    } catch {
      if (retries > 0) {
        // Retry after brief delay — API may be temporarily busy
        setTimeout(() => checkPlugin(retries - 1), 1000);
      } else {
        setPlugin(null);
        setCheckFailed(true);
        setChecked(true);
      }
    }
  }, [pluginId]);

  const retryCheck = () => {
    setChecked(false);
    setCheckFailed(false);
    checkPlugin();
  };

  useEffect(() => {
    checkPlugin();
  }, [checkPlugin]);

  useEffect(() => {
    const handler = () => checkPlugin();
    window.addEventListener('plugin-status-changed', handler);
    return () => window.removeEventListener('plugin-status-changed', handler);
  }, [checkPlugin]);

  if (!checked) {
    return <div style={{ padding: 48, textAlign: 'center' }}><Spin /></div>;
  }

  if (checkFailed) {
    return (
      <Result
        status="warning"
        title={t('pluginGuard.checkFailedTitle')}
        subTitle={t('pluginGuard.checkFailedSubTitle')}
        extra={<Button type="primary" onClick={retryCheck}>{t('pluginGuard.recheck')}</Button>}
      />
    );
  }

  if (!plugin?.loaded) {
    return (
      <Result
        icon={<StopOutlined style={{ color: '#ff4d4f' }} />}
        title={t('pluginGuard.notEnabledTitle')}
        subTitle={t('pluginGuard.notEnabledSubTitle')}
        extra={<Button type="primary" onClick={() => navigate('/plugin-center')}>{t('pluginGuard.goToPluginManagement')}</Button>}
      />
    );
  }

  if (requireLicense && plugin.layer === 'extension' && !plugin.authorized) {
    return (
      <Result
        status="403"
        title={t('pluginGuard.notAuthorizedTitle')}
        subTitle={t('pluginGuard.notAuthorizedSubTitle', { pluginId })}
        extra={<Button onClick={() => navigate('/about')}>{t('pluginGuard.goToActivate')}</Button>}
      />
    );
  }

  return <>{children}</>;
}
