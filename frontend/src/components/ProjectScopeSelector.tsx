import { useEffect, useMemo, useState } from 'react';
import type { CSSProperties } from 'react';
import { Select, Space } from 'antd';
import { useTranslation } from 'react-i18next';
import {
  getDefaultProject,
  listProjectFolders,
  listProjects,
  type ProjectFolder,
  type ProjectSpace,
} from '../api/projects';

export interface ProjectScope {
  projectId?: number;
  folderId?: number;
}

interface ProjectScopeSelectorProps extends ProjectScope {
  onChange: (scope: ProjectScope) => void;
  showFolder?: boolean;
  style?: CSSProperties;
  disabled?: boolean;
}

export default function ProjectScopeSelector({
  projectId,
  folderId,
  onChange,
  showFolder = true,
  style,
  disabled,
}: ProjectScopeSelectorProps) {
  const { t } = useTranslation();
  const [projects, setProjects] = useState<ProjectSpace[]>([]);
  const [folders, setFolders] = useState<ProjectFolder[]>([]);
  const [projectLoading, setProjectLoading] = useState(false);
  const [folderLoading, setFolderLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setProjectLoading(true);
    Promise.all([listProjects({ status: 'enabled' }), getDefaultProject()])
      .then(([listRes, defaultRes]) => {
        if (cancelled) return;
        const items = listRes.data.items || [];
        setProjects(items);
        if (!projectId && defaultRes.data.id) {
          onChange({ projectId: defaultRes.data.id, folderId: defaultRes.data.root_folder_id || undefined });
        }
      })
      .catch(() => {
        if (!cancelled) setProjects([]);
      })
      .finally(() => {
        if (!cancelled) setProjectLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!projectId || !showFolder) {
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
        if (!folderId && items.length > 0) {
          const root = items.find(item => !item.parent_id) || items[0];
          onChange({ projectId, folderId: root.id });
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
  }, [projectId, showFolder]);

  const projectOptions = useMemo(
    () => projects.map(project => ({
      label: project.project_name,
      value: project.id,
    })),
    [projects],
  );

  const folderOptions = useMemo(
    () => folders.map(folder => ({
      label: folder.path === '/' ? folder.folder_name : `${folder.path}`,
      value: folder.id,
    })),
    [folders],
  );

  const visibleProjectId = projectOptions.some(option => option.value === projectId) ? projectId : undefined;
  const visibleFolderId = folderOptions.some(option => option.value === folderId) ? folderId : undefined;

  return (
    <Space wrap style={style}>
      <Select
        value={visibleProjectId}
        loading={projectLoading}
        disabled={disabled}
        placeholder={t('project.selectProject')}
        style={{ width: 200 }}
        options={projectOptions}
        onChange={value => onChange({ projectId: value, folderId: undefined })}
      />
      {showFolder && (
        <Select
          value={visibleFolderId}
          loading={folderLoading}
          disabled={disabled || !projectId}
          placeholder={t('project.selectFolder')}
          style={{ width: 180 }}
          options={folderOptions}
          onChange={value => onChange({ projectId, folderId: value })}
        />
      )}
    </Space>
  );
}
