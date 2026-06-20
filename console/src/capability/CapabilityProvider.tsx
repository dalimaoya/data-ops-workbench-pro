import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { fetchCapabilityStatus } from '../api';
import { CapabilityContext } from './CapabilityContext';
import type { CapabilityKey } from './types';

// 启动拉取 /api/capability/status,提供 key→enabled 投影。预埋:能力开关层
// 已就位,但前端按需用 <CapabilityGate> 渐进接入(吸收自 smart-data-platform)。
export function CapabilityProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Record<CapabilityKey, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true); setError(null);
    try { setStatus(await fetchCapabilityStatus()); }
    catch (e) { setError(e instanceof Error ? e.message : '能力开关加载失败'); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  // 失败/未加载时默认显示(fail-open):只有后端明确返 false 才隐藏,避免加载期闪隐。
  // 真正的安全边界是后端 require_capability(关闭返 403),前端 Gate 只做 UX。
  const isEnabled = useCallback((cap: CapabilityKey) => status[cap] !== false, [status]);
  const value = useMemo(
    () => ({ loading, error, status, isEnabled, refresh }),
    [loading, error, status, isEnabled, refresh],
  );

  return <CapabilityContext.Provider value={value}>{children}</CapabilityContext.Provider>;
}
