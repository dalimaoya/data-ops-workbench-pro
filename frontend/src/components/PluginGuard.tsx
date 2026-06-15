import { useEffect, useState, useCallback } from 'react';
import { Result, Button, Spin } from 'antd';
import { useNavigate } from 'react-router-dom';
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
        title="插件状态校验失败"
        subTitle="暂时无法确认插件启用和账号授权状态，请稍后重试"
        extra={<Button type="primary" onClick={retryCheck}>重新校验</Button>}
      />
    );
  }

  if (!plugin?.loaded) {
    return (
      <Result
        icon={<StopOutlined style={{ color: '#ff4d4f' }} />}
        title="该插件未启用"
        subTitle="请前往插件管理开启此功能"
        extra={<Button type="primary" onClick={() => navigate('/plugin-center')}>前往插件管理</Button>}
      />
    );
  }

  if (requireLicense && plugin.layer === 'extension' && !plugin.authorized) {
    return (
      <Result
        status="403"
        title="当前账号未开通此功能"
        subTitle={`插件标识：${pluginId}，请激活或联系管理员开通`}
        extra={<Button onClick={() => navigate('/about')}>前往激活</Button>}
      />
    );
  }

  return <>{children}</>;
}
