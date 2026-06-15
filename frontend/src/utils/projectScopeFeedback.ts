type ScopeProject = {
  project_name?: string;
};

type ScopeFolder = {
  folder_name?: string;
  path?: string;
};

interface ProjectScopedEmptyTextOptions {
  projectId?: number;
  folderId?: number;
  currentProject?: ScopeProject;
  currentFolder?: ScopeFolder;
  permissionLoading?: boolean;
  effectiveActions?: string[];
  fallbackText: string;
  noProjectText?: string;
  loadingText?: string;
  noPermissionText?: string;
}

export function formatProjectScopeLabel(
  projectId?: number,
  folderId?: number,
  currentProject?: ScopeProject,
  currentFolder?: ScopeFolder,
) {
  const projectLabel = currentProject?.project_name || (projectId ? `项目 #${projectId}` : '未选择项目');
  const folderLabel = currentFolder?.path === '/'
    ? currentFolder.folder_name
    : currentFolder?.path || (folderId ? `目录 #${folderId}` : '');
  return [projectLabel, folderLabel].filter(Boolean).join(' / ');
}

export function buildProjectScopedEmptyText(options: ProjectScopedEmptyTextOptions) {
  const {
    projectId,
    folderId,
    currentProject,
    currentFolder,
    permissionLoading,
    effectiveActions = [],
    fallbackText,
    noProjectText = '请先选择项目空间',
    loadingText = '正在校验当前项目/目录权限',
    noPermissionText,
  } = options;

  if (!projectId) return noProjectText;
  if (permissionLoading) return loadingText;
  if (!effectiveActions.length) {
    return noPermissionText || `当前账号在${formatProjectScopeLabel(projectId, folderId, currentProject, currentFolder)}暂无项目目录授权，可联系管理员在“项目权限”中授予对应操作。`;
  }
  return fallbackText;
}
