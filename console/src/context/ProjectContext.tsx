import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { fetchProjects } from '../api';
import type { Project } from '../api/types';

// 项目 = 隔离脊柱。当前项目持久化到 localStorage;真实联调时所有请求带 project_id。
interface ProjectCtxValue {
  projects: Project[];
  currentProjectId: number | null;
  current: Project | null;
  loading: boolean;
  setCurrentProjectId: (id: number) => void;
  refresh: () => void;
}

const Ctx = createContext<ProjectCtxValue | null>(null);
const LS_KEY = 'console.current_project_id';

export function ProjectProvider({ children }: { children: ReactNode }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [currentProjectId, setId] = useState<number | null>(() => {
    const v = localStorage.getItem(LS_KEY);
    return v ? Number(v) : null;
  });

  const load = () => {
    if (!localStorage.getItem('token')) { setLoading(false); return; }
    setLoading(true);
    fetchProjects()
      .then((ps) => {
        setProjects(ps);
        setId((prev) => prev ?? ps.find((p) => p.is_default)?.id ?? ps[0]?.id ?? null);
      })
      .catch(() => { /* 401 → 拦截器已跳登录 */ })
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  const setCurrentProjectId = (id: number) => {
    setId(id);
    localStorage.setItem(LS_KEY, String(id));
  };

  const current = projects.find((p) => p.id === currentProjectId) ?? null;

  return (
    <Ctx.Provider value={{ projects, currentProjectId, current, loading, setCurrentProjectId, refresh: load }}>
      {children}
    </Ctx.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useProject(): ProjectCtxValue {
  const c = useContext(Ctx);
  if (!c) throw new Error('useProject must be used within ProjectProvider');
  return c;
}
