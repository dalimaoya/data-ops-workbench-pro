import type { ReactNode } from 'react';
import { useCapability } from './useCapability';
import type { CapabilityKey } from './types';

// 能力开关关闭时隐藏 children(可给 fallback)。仅 UX;后端 require_capability 才是硬边界。
export function CapabilityGate({ cap, fallback = null, children }: { cap: CapabilityKey; fallback?: ReactNode; children: ReactNode }) {
  const { isEnabled } = useCapability();
  return <>{isEnabled(cap) ? children : fallback}</>;
}
