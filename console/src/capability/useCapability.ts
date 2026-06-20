import { useContext } from 'react';
import { CapabilityContext } from './CapabilityContext';
import type { CapabilityContextValue } from './types';

// eslint-disable-next-line react-refresh/only-export-components
export function useCapability(): CapabilityContextValue {
  const ctx = useContext(CapabilityContext);
  if (ctx === null) throw new Error('useCapability must be used inside <CapabilityProvider>');
  return ctx;
}
