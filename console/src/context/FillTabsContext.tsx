import { createContext, useContext, useState, type ReactNode } from 'react';
import type { FormItem } from '../api/types';

// 填报工作台:同时打开多张表(多标签页),每个标签独立持有未保存的填报数据。
interface FillTabsValue {
  tabs: FormItem[];
  activeId: number | null;
  openForm: (f: FormItem) => void;
  closeForm: (id: number) => void;
  setActive: (id: number) => void;
}

const Ctx = createContext<FillTabsValue | null>(null);

export function FillTabsProvider({ children }: { children: ReactNode }) {
  const [tabs, setTabs] = useState<FormItem[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);

  const openForm = (f: FormItem) => {
    setTabs((prev) => (prev.some((t) => t.id === f.id) ? prev : [...prev, f]));
    setActiveId(f.id);
  };

  const closeForm = (id: number) => {
    setTabs((prev) => {
      const next = prev.filter((t) => t.id !== id);
      setActiveId((cur) => (cur === id ? (next[next.length - 1]?.id ?? null) : cur));
      return next;
    });
  };

  return (
    <Ctx.Provider value={{ tabs, activeId, openForm, closeForm, setActive: setActiveId }}>
      {children}
    </Ctx.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useFillTabs(): FillTabsValue {
  const c = useContext(Ctx);
  if (!c) throw new Error('useFillTabs must be used within FillTabsProvider');
  return c;
}
