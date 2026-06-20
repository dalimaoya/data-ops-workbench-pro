import { createContext } from 'react';
import type { CapabilityContextValue } from './types';

export const CapabilityContext = createContext<CapabilityContextValue | null>(null);
