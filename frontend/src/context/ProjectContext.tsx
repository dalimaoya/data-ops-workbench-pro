import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  getDefaultProject,
  getEffectiveProjectFolderPermissions,
  listProjectFolders,
  listProjects,
  type ProjectFolder,
  type ProjectSpace,
} from '../api/projects';

const STORAGE_KEY = 'dataops.currentProjectScope';
const PROJECT_QUERY_KEY = 'project_id';
const FOLDER_QUERY_KEY = 'folder_id';

export interface ProjectScope {
  projectId?: number;
  folderId?: number;
}

interface ProjectContextValue extends ProjectScope {
  projects: ProjectSpace[];
  folders: ProjectFolder[];
  currentProject?: ProjectSpace;
  currentFolder?: ProjectFolder;
  loading: boolean;
  projectLoading: boolean;
  folderLoading: boolean;
  permissionLoading: boolean;
  // True once permissions have resolved at least once for the current scope
  // (or once project resolution finished with no project to scope). Route
  // guards must wait for this before deciding access, otherwise the initial
  // empty effectiveActions wrongly reads as "no permission".
  permissionsReady: boolean;
  effectiveActions: string[];
  hasProjectAction: (action: string) => boolean;
  setProjectScope: (scope: ProjectScope) => void;
  refreshProjects: () => Promise<void>;
  refreshPermissions: () => Promise<void>;
}

const ProjectContext = createContext<ProjectContextValue | null>(null);

function parsePositiveNumber(value: string | null): number | undefined {
  if (!value) return undefined;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
}

function readUrlScope(search: string): ProjectScope {
  const params = new URLSearchParams(search);
  return {
    projectId: parsePositiveNumber(params.get(PROJECT_QUERY_KEY)),
    folderId: parsePositiveNumber(params.get(FOLDER_QUERY_KEY)),
  };
}

function readSavedScope(): ProjectScope {
  if (typeof window === 'undefined') return {};
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '{}');
    return {
      projectId: parsed.projectId ? Number(parsed.projectId) : undefined,
      folderId: parsed.folderId ? Number(parsed.folderId) : undefined,
    };
  } catch {
    return {};
  }
}

function saveScope(scope: ProjectScope) {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(scope));
}

export function ProjectProvider({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const savedScope = useMemo(readSavedScope, []);
  const initialUrlScope = useMemo(() => readUrlScope(location.search), []);
  const [projectId, setProjectId] = useState<number | undefined>(initialUrlScope.projectId || savedScope.projectId);
  const [folderId, setFolderId] = useState<number | undefined>(
    initialUrlScope.projectId ? initialUrlScope.folderId : savedScope.folderId,
  );
  const [projects, setProjects] = useState<ProjectSpace[]>([]);
  const [folders, setFolders] = useState<ProjectFolder[]>([]);
  const [effectiveActions, setEffectiveActions] = useState<string[]>([]);
  const [projectLoading, setProjectLoading] = useState(false);
  const [folderLoading, setFolderLoading] = useState(false);
  const [permissionLoading, setPermissionLoading] = useState(false);
  const [permissionsReady, setPermissionsReady] = useState(false);
  const urlScope = useMemo(() => readUrlScope(location.search), [location.search]);
  const folderIdRef = useRef(folderId);

  useEffect(() => {
    folderIdRef.current = folderId;
  }, [folderId]);

  const refreshProjects = useCallback(async () => {
    setProjectLoading(true);
    try {
      const [listRes, defaultRes] = await Promise.all([
        listProjects({ status: 'enabled' }),
        getDefaultProject(),
      ]);
      const items = listRes.data.items || [];
      setProjects(items);

      const savedProject = items.find(item => item.id === savedScope.projectId);
      const defaultProject = items.find(item => item.id === defaultRes.data.id) || items[0];
      const nextProjectId = savedProject?.id || defaultProject?.id;
      const nextFolderId = savedProject?.id === savedScope.projectId
        ? savedScope.folderId
        : defaultRes.data.root_folder_id || undefined;

      if (nextProjectId) {
        setProjectId(current => items.some(item => item.id === current) ? current : nextProjectId);
        setFolderId(current => current || nextFolderId);
      }
    } finally {
      setProjectLoading(false);
    }
  }, [savedScope.folderId, savedScope.projectId]);

  useEffect(() => {
    if (!urlScope.projectId) return;
    if (urlScope.projectId !== projectId) {
      setProjectId(urlScope.projectId);
      setFolderId(urlScope.folderId);
      return;
    }
    if (urlScope.folderId && urlScope.folderId !== folderId) {
      setFolderId(urlScope.folderId);
    }
    // Only react to URL changes. If this effect also runs on local folderId
    // changes, the old URL can overwrite a freshly selected folder before the
    // URL sync effect writes the new value.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlScope.folderId, urlScope.projectId]);

  useEffect(() => {
    refreshProjects().catch(() => {
      setProjects([]);
    });
  }, [refreshProjects]);

  useEffect(() => {
    if (!projectId) {
      setFolders([]);
      return;
    }
    let cancelled = false;
    setFolderLoading(true);
    listProjectFolders(projectId)
      .then(res => {
        if (cancelled) return;
        const items = res.data.items || [];
        setFolders(items);
        const activeFolderId = folderIdRef.current;
        const currentFolder = activeFolderId ? items.find(item => item.id === activeFolderId) : undefined;
        if (!currentFolder) {
          const root = items.find(item => !item.parent_id) || items[0];
          setFolderId(root?.id);
        }
      })
      .catch(() => {
        if (!cancelled) setFolders([]);
      })
      .finally(() => {
        if (!cancelled) setFolderLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    if (projectId) saveScope({ projectId, folderId });
  }, [folderId, projectId]);

  useEffect(() => {
    if (!projectId) return;
    const params = new URLSearchParams(location.search);
    let changed = false;

    if (params.get(PROJECT_QUERY_KEY) !== String(projectId)) {
      params.set(PROJECT_QUERY_KEY, String(projectId));
      changed = true;
    }

    if (folderId) {
      if (params.get(FOLDER_QUERY_KEY) !== String(folderId)) {
        params.set(FOLDER_QUERY_KEY, String(folderId));
        changed = true;
      }
    } else if (params.has(FOLDER_QUERY_KEY)) {
      params.delete(FOLDER_QUERY_KEY);
      changed = true;
    }

    if (changed) {
      const search = params.toString();
      navigate(
        {
          pathname: location.pathname,
          search: search ? `?${search}` : '',
          hash: location.hash,
        },
        { replace: true },
      );
    }
  }, [folderId, location.hash, location.pathname, location.search, navigate, projectId]);

  const refreshPermissions = useCallback(async () => {
    if (!projectId) {
      setEffectiveActions([]);
      setPermissionsReady(true);
      return;
    }
    setPermissionLoading(true);
    try {
      const res = await getEffectiveProjectFolderPermissions(projectId, {
        folder_id: folderId,
        action: 'view',
      });
      setEffectiveActions(res.data.actions || []);
    } catch {
      setEffectiveActions([]);
    } finally {
      setPermissionLoading(false);
      setPermissionsReady(true);
    }
  }, [folderId, projectId]);

  useEffect(() => {
    refreshPermissions();
  }, [refreshPermissions]);

  const setProjectScope = useCallback((scope: ProjectScope) => {
    setProjectId(scope.projectId);
    setFolderId(scope.folderId);
  }, []);

  const hasProjectAction = useCallback((action: string) => (
    effectiveActions.includes(action)
  ), [effectiveActions]);

  const value = useMemo<ProjectContextValue>(() => {
    const currentProject = projects.find(item => item.id === projectId);
    const currentFolder = folders.find(item => item.id === folderId);
    return {
      projectId,
      folderId,
      projects,
      folders,
      currentProject,
      currentFolder,
      loading: projectLoading || folderLoading || permissionLoading,
      projectLoading,
      folderLoading,
      permissionLoading,
      permissionsReady,
      effectiveActions,
      hasProjectAction,
      setProjectScope,
      refreshProjects,
      refreshPermissions,
    };
  }, [
    effectiveActions,
    folderId,
    folderLoading,
    folders,
    hasProjectAction,
    permissionLoading,
    permissionsReady,
    projectId,
    projectLoading,
    projects,
    refreshPermissions,
    refreshProjects,
    setProjectScope,
  ]);

  return <ProjectContext.Provider value={value}>{children}</ProjectContext.Provider>;
}

export function useProjectContext() {
  const value = useContext(ProjectContext);
  if (!value) {
    throw new Error('useProjectContext must be used within ProjectProvider');
  }
  return value;
}
