/**
 * Persists the last-selected datasource + database PER PROJECT for the table
 * onboarding / maintenance list pages, so returning to a page restores the
 * user's previous pick instead of re-defaulting to the first healthy datasource
 * on every mount. Keyed by project so switching projects remembers each one's
 * last selection. Mirrors the localStorage approach of `dataops.currentProjectScope`.
 */
const KEY = 'dataops.tableScope';

export interface TableScope {
  datasourceId?: number;
  dbName?: string;
}

type Store = Record<string, TableScope>;

function readStore(): Store {
  if (typeof window === 'undefined') return {};
  try {
    return JSON.parse(window.localStorage.getItem(KEY) || '{}') || {};
  } catch {
    return {};
  }
}

/** Last selection saved for the given project (empty if none). */
export function readTableScope(projectId?: number): TableScope {
  if (!projectId) return {};
  return readStore()[String(projectId)] || {};
}

/** Merge a partial selection into the given project's saved scope. */
export function saveTableScope(projectId: number | undefined, patch: TableScope): void {
  if (!projectId || typeof window === 'undefined') return;
  const store = readStore();
  store[String(projectId)] = { ...(store[String(projectId)] || {}), ...patch };
  try {
    window.localStorage.setItem(KEY, JSON.stringify(store));
  } catch {
    /* ignore quota / private-mode errors */
  }
}
