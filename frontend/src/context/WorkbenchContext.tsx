/**
 * Workbench projection: resolves which of the three role-projected workbenches
 * (fill / manage / ops) the current user sees, over the shared project+folder
 * permission model. The three target roles map cleanly:
 *  - 管理员 admin/superadmin -> all three workbenches
 *  - 运维   operator         -> ops (data-ops toolbox) + fill, plus manage when
 *                              granted manage_form/approve on the active folder
 *  - 填报   filler/viewer/…  -> fill only (manage if granted manage_form/approve)
 * Admin-only ops items stay hidden inside ops via per-item role gating, so
 * operator sees the data-ops subset, not the full admin toolbox.
 */
import { createContext, useContext, useState, useEffect, useMemo, type ReactNode } from 'react';
import { useAuth } from './AuthContext';
import { useProjectContext } from './ProjectContext';
import type { WorkbenchMode } from '../layouts/menu/menu';

const STORAGE_KEY = 'dataops.workbenchMode';

/** Workbenches available to a (role, effectiveActions) pair. First entry is the default. */
export function availableWorkbenches(role: string, actions: string[]): WorkbenchMode[] {
  if (role === 'superadmin' || role === 'admin') return ['ops', 'manage', 'fill'];
  const canManage = actions.includes('manage_form') || actions.includes('approve');
  if (role === 'operator') return canManage ? ['ops', 'manage', 'fill'] : ['ops', 'fill'];
  return canManage ? ['manage', 'fill'] : ['fill'];
}

interface WorkbenchContextValue {
  mode: WorkbenchMode;
  availableModes: WorkbenchMode[];
  setMode: (mode: WorkbenchMode) => void;
}

const WorkbenchContext = createContext<WorkbenchContextValue | undefined>(undefined);

function readStored(): WorkbenchMode | null {
  if (typeof window === 'undefined') return null;
  const s = window.localStorage.getItem(STORAGE_KEY);
  return s === 'fill' || s === 'manage' || s === 'ops' ? s : null;
}

export function WorkbenchProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const { effectiveActions } = useProjectContext();
  const role = user?.role || '';

  const availableModes = useMemo(
    () => availableWorkbenches(role, effectiveActions),
    [role, effectiveActions],
  );

  const [manual, setManual] = useState<WorkbenchMode | null>(readStored);

  // Drop a stored choice that the current scope no longer permits.
  useEffect(() => {
    if (manual && !availableModes.includes(manual)) setManual(null);
  }, [availableModes, manual]);

  const mode: WorkbenchMode = manual && availableModes.includes(manual) ? manual : availableModes[0];

  const setMode = (next: WorkbenchMode) => {
    setManual(next);
    if (typeof window !== 'undefined') window.localStorage.setItem(STORAGE_KEY, next);
  };

  const value = useMemo<WorkbenchContextValue>(
    () => ({ mode, availableModes, setMode }),
    [mode, availableModes],
  );

  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
}

export function useWorkbench() {
  const ctx = useContext(WorkbenchContext);
  if (!ctx) throw new Error('useWorkbench must be used within WorkbenchProvider');
  return ctx;
}
