import { api } from './request';

export interface ProjectMemoryEntry {
  id: number;
  project_id: number;
  folder_id?: number | null;
  memory_type: string;
  key: string;
  value: string;
  aliases: string[];
  source_type: string;
  confidence: number;
  status: string;
  usage_count: number;
  last_used_at?: string | null;
  remark?: string | null;
  created_by?: string;
  created_at?: string;
  updated_by?: string;
  updated_at?: string;
}

export interface ProjectMemoryPayload {
  project_id?: number;
  folder_id?: number;
  memory_type: string;
  key: string;
  value: string;
  aliases?: string[];
  source_type?: string;
  confidence?: number;
  status?: string;
  remark?: string;
}

export interface ProjectMemoryContext {
  project_id: number;
  items: ProjectMemoryEntry[];
  context_text: string;
}

export interface ProjectMemoryUpsertResponse {
  item: ProjectMemoryEntry;
  created: boolean;
  action: 'created' | 'updated' | 'kept_manual' | string;
}

export const listProjectMemory = (params?: Record<string, unknown>) =>
  api.get<{ total: number; items: ProjectMemoryEntry[] }>('/project-memory', { params });

export const createProjectMemory = (data: ProjectMemoryPayload) =>
  api.post<ProjectMemoryEntry>('/project-memory', data);

export const upsertProjectMemory = (data: ProjectMemoryPayload) =>
  api.post<ProjectMemoryUpsertResponse>('/project-memory/upsert', data);

export const updateProjectMemory = (id: number, data: Partial<ProjectMemoryPayload>) =>
  api.put<ProjectMemoryEntry>(`/project-memory/${id}`, data);

export const deleteProjectMemory = (id: number) =>
  api.delete<{ success: boolean }>(`/project-memory/${id}`);

export const getProjectMemoryContext = (params?: Record<string, unknown>) =>
  api.get<ProjectMemoryContext>('/project-memory/context', { params });
