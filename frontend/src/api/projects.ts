import { api } from './request';

export interface ProjectSpace {
  id: number;
  project_code: string;
  project_name: string;
  project_type: string;
  status: string;
  owner_user?: string;
  default_datasource_id?: number | null;
  remark?: string;
  created_at?: string;
  updated_at?: string;
  root_folder_id?: number | null;
}

export interface ProjectFolder {
  id: number;
  project_id: number;
  parent_id?: number | null;
  folder_name: string;
  folder_type: string;
  path: string;
  sort_no: number;
  remark?: string;
}

export interface ProjectFolderPermission {
  id: number;
  project_id: number;
  folder_id?: number | null;
  subject_type: 'user' | 'role';
  subject_id: string;
  actions: string[];
  status: string;
  remark?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ProjectFolderPermissionPayload {
  folder_id?: number | null;
  subject_type: 'user' | 'role';
  subject_id: string;
  actions: string[];
  remark?: string | null;
}

export interface ProjectFolderPermissionUpdatePayload {
  actions: string[];
  status?: string;
  remark?: string | null;
}

export interface EffectiveProjectFolderPermissions {
  actions: string[];
  action: string;
  allowed: boolean;
  permitted_folder_ids: number[];
}

export const listProjects = (params?: Record<string, unknown>) =>
  api.get<{ items: ProjectSpace[] }>('/projects', { params });

export const getDefaultProject = () =>
  api.get<ProjectSpace>('/projects/default');

export const listProjectFolders = (projectId: number) =>
  api.get<{ items: ProjectFolder[] }>(`/projects/${projectId}/folders`);

export const listProjectPermissionActions = (projectId: number) =>
  api.get<{ items: string[] }>(`/projects/${projectId}/folder-permissions/actions`);

export const listProjectFolderPermissions = (
  projectId: number,
  params?: { folder_id?: number; include_project_scope?: boolean },
) =>
  api.get<{ items: ProjectFolderPermission[] }>(`/projects/${projectId}/folder-permissions`, { params });

export const saveProjectFolderPermission = (projectId: number, data: ProjectFolderPermissionPayload) =>
  api.post<ProjectFolderPermission>(`/projects/${projectId}/folder-permissions`, data);

export const updateProjectFolderPermission = (
  projectId: number,
  permissionId: number,
  data: ProjectFolderPermissionUpdatePayload,
) =>
  api.put<ProjectFolderPermission>(`/projects/${projectId}/folder-permissions/${permissionId}`, data);

export const deleteProjectFolderPermission = (projectId: number, permissionId: number) =>
  api.delete(`/projects/${projectId}/folder-permissions/${permissionId}`);

export const getEffectiveProjectFolderPermissions = (
  projectId: number,
  params?: { folder_id?: number; action?: string },
) =>
  api.get<EffectiveProjectFolderPermissions>(`/projects/${projectId}/folder-permissions/effective`, { params });
