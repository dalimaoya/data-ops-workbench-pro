import { useEffect, useState } from 'react';
import { Alert } from 'antd';
import { fetchLicenseStateLite } from '../api';
import type { LicenseStateLite } from '../api/types';

const day = (s: string | null) => (s ? s.slice(0, 10) : '');

// 全平台授权横幅:解决「授权静默过期/进宽限却无提示」。任意登录用户可见。
// 仅在需要提醒时渲染(过期/宽限/试用/临近到期),其余返回 null 不打扰。
export default function LicenseBanner() {
  const [s, setS] = useState<LicenseStateLite | null>(null);

  useEffect(() => {
    fetchLicenseStateLite().then(setS).catch(() => setS(null));
  }, []);

  if (!s) return null;

  if (s.state === 'expired') {
    return <Alert banner type="error" showIcon
      message="授权已过期,付费功能已停用。请前往「系统设置 › 授权管理」导入新授权。" />;
  }
  if (s.state === 'grace') {
    return <Alert banner type="warning" showIcon
      message={`授权已到期,宽限期至 ${day(s.grace_until)},读写仍可继续,请尽快续期。`} />;
  }
  if (s.stage === 'TRIAL' && s.state === 'active') {
    return <Alert banner type="info" showIcon
      message={`试用版授权${s.expires_at ? `,试用期至 ${day(s.expires_at)}` : ''},到期后将降级为免费档。`} />;
  }
  if (s.state === 'active' && s.expires_at) {
    const daysLeft = Math.ceil((new Date(s.expires_at).getTime() - Date.now()) / 86400000);
    if (daysLeft >= 0 && daysLeft <= 15) {
      return <Alert banner type="warning" showIcon
        message={`授权将于 ${day(s.expires_at)} 到期(剩 ${daysLeft} 天),请及时续期。`} />;
    }
  }
  return null;
}
