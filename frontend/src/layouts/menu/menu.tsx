/**
 * Role-projected menu model.
 *
 * One shared backend tree (project + folder + effectiveActions) is projected
 * into three workbenches. `buildWorkbenchMenu(mode, ...)` returns the same
 * MenuGroup[] shape the sidebar already renders, so the renderer is unchanged.
 *  - ops    : the full data-ops toolbox (admin/superadmin only)
 *  - manage : reporting admin (form/task management, review, approval)
 *  - fill    : filler workbench (my filling)
 */
import {
  DatabaseOutlined,
  TableOutlined,
  ToolOutlined,
  FileTextOutlined,
  HistoryOutlined,
  HomeOutlined,
  TeamOutlined,
  AuditOutlined,
  LockOutlined,
  RobotOutlined,
  CloudServerOutlined,
  MedicineBoxOutlined,
  ImportOutlined,
  ScheduleOutlined,
  ConsoleSqlOutlined,
  SendOutlined,
  SwapOutlined,
  CodeOutlined,
  SettingOutlined,
  AppstoreOutlined,
  FundProjectionScreenOutlined,
  FormOutlined,
  ProfileOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';

export type WorkbenchMode = 'fill' | 'manage' | 'ops';

export interface MenuItem {
  key: string;
  icon: React.ReactNode;
  labelKey: string;
  roles?: string[];
  children?: MenuItem[];
  disabled?: boolean;
  upgradeTag?: boolean;
}

export interface MenuGroup {
  groupLabel: string;
  groupLabelKey: string;
  items: MenuItem[];
}

export interface PluginStatus {
  name: string;
  loaded: boolean;
  layer?: string;
  category?: string;
  authorized?: boolean;
}

interface PluginMenuDef {
  pluginName: string;
  menuItem: MenuItem;
  parentGroup?: string;
}

// ── Ops workbench: the existing data-ops toolbox ──

const dataAccessItems: MenuItem[] = [
  { key: '/', icon: <HomeOutlined />, labelKey: 'menu.dashboard' },
  { key: '/datasource', icon: <DatabaseOutlined />, labelKey: 'menu.datasource', roles: ['admin'] },
];

const tableOnboardingItems: MenuItem[] = [
  { key: '/table-config', icon: <TableOutlined />, labelKey: 'menu.singleTableConfig', roles: ['admin'] },
];

const tableOnboardingPluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-batch-ops', menuItem: { key: '/db-maintenance', icon: <DatabaseOutlined />, labelKey: 'menu.batchTableConfig', roles: ['admin', 'operator'] } },
];

const dataMaintenanceItems: MenuItem[] = [
  { key: '/data-maintenance', icon: <ToolOutlined />, labelKey: 'menu.dataMaintenance' },
  // 结果数据填报（运维回写）保留在数据运维域；面向业务部门的"我的填报"在 fill 工作台。
  { key: '/form-fill', icon: <FormOutlined />, labelKey: 'menu.formFill', roles: ['admin', 'operator'] },
];

const dataMaintenancePluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-smart-import', menuItem: { key: '/smart-import', icon: <ImportOutlined />, labelKey: 'menu.smartImport', roles: ['admin', 'operator'] } },
  { pluginName: 'plugin-data-compare', menuItem: { key: '/data-compare', icon: <SwapOutlined />, labelKey: 'menu.dataCompare', roles: ['admin', 'operator'] } },
  { pluginName: 'plugin-approval', menuItem: { key: '/approval-center', icon: <AuditOutlined />, labelKey: 'menu.approvalCenter', roles: ['admin', 'operator'] } },
];

const versionMaintenanceItems: MenuItem[] = [
  { key: '/data-scene', icon: <FundProjectionScreenOutlined />, labelKey: 'menu.dataScene', roles: ['admin'] },
];

const dataRollbackItems: MenuItem[] = [
  // operator may browse/preview backup versions (backup_version allows
  // admin|operator); the destructive rollback action stays admin-gated server-side.
  { key: '/version-rollback', icon: <HistoryOutlined />, labelKey: 'menu.versionRollback', roles: ['admin', 'operator'] },
];

const tableManagementPluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-db-manager', menuItem: { key: '/db-manager', icon: <ConsoleSqlOutlined />, labelKey: 'menu.dbManager', roles: ['admin'] } },
  { pluginName: 'plugin-sql-console', menuItem: { key: '/sql-console', icon: <CodeOutlined />, labelKey: 'menu.sqlConsole', roles: ['admin'] } },
];

const logAuditItems: MenuItem[] = [
  { key: '/log-center', icon: <FileTextOutlined />, labelKey: 'menu.logCenter' },
];

const logAuditPluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-health-check', menuItem: { key: '/health-check', icon: <MedicineBoxOutlined />, labelKey: 'menu.healthCheck', roles: ['admin'] } },
];

const automationNotificationPluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-scheduler', menuItem: { key: '/scheduler', icon: <ScheduleOutlined />, labelKey: 'menu.scheduler', roles: ['admin'] } },
  { pluginName: 'plugin-notification-push', menuItem: { key: '/notification-push', icon: <SendOutlined />, labelKey: 'menu.notificationPush', roles: ['admin'] } },
];

const systemSettingItems: MenuItem[] = [
  { key: '/user-management', icon: <TeamOutlined />, labelKey: 'menu.userManagement', roles: ['admin'] },
  { key: '/project-permissions', icon: <LockOutlined />, labelKey: 'menu.projectPermissions', roles: ['admin'] },
  { key: '/plugin-center', icon: <AppstoreOutlined />, labelKey: 'menu.pluginCenter', roles: ['superadmin'] },
  { key: '/license', icon: <SafetyCertificateOutlined />, labelKey: 'menu.license', roles: ['admin'] },
  { key: '/ai-config', icon: <RobotOutlined />, labelKey: 'menu.aiConfig', roles: ['admin'] },
];

const systemSettingPluginDefs: PluginMenuDef[] = [
  { pluginName: 'plugin-backup', menuItem: { key: '/platform-backup', icon: <CloudServerOutlined />, labelKey: 'menu.platformBackup', roles: ['admin'] } },
];

const systemSettingTailItems: MenuItem[] = [
  { key: '/about', icon: <SettingOutlined />, labelKey: 'menu.about' },
];

/** Collect plugin menu items from a definition list, handling parentGroup nesting. */
function collectPluginItems(defs: PluginMenuDef[], loadedSet: Set<string>, baseItems: MenuItem[]): MenuItem[] {
  const topLevel: MenuItem[] = [];
  for (const def of defs) {
    if (!def.pluginName.startsWith('__') && !loadedSet.has(def.pluginName)) continue;
    if (def.parentGroup) {
      const group = baseItems.find(i => i.key === def.parentGroup);
      if (group) {
        if (!group.children) group.children = [];
        group.children.push({ ...def.menuItem });
      }
    } else {
      topLevel.push({ ...def.menuItem });
    }
  }
  return topLevel;
}

function buildOpsMenuGroups(loadedPlugins: PluginStatus[]): MenuGroup[] {
  const loadedSet = new Set(
    loadedPlugins
      .filter(p => p.loaded && (p.layer === 'builtin' || p.authorized !== false))
      .map(p => p.name)
  );
  const groups: MenuGroup[] = [];

  const tableOnboardingPluginItems = collectPluginItems(tableOnboardingPluginDefs, loadedSet, []);
  const dataMaintenancePluginItems = collectPluginItems(dataMaintenancePluginDefs, loadedSet, []);
  const tableManagementItems = collectPluginItems(tableManagementPluginDefs, loadedSet, []);
  const logAuditPluginItems = collectPluginItems(logAuditPluginDefs, loadedSet, []);
  const automationNotificationItems = collectPluginItems(automationNotificationPluginDefs, loadedSet, []);
  const systemSettingPluginItems = collectPluginItems(systemSettingPluginDefs, loadedSet, []);

  groups.push({ groupLabel: '数据接入', groupLabelKey: 'menu.dataAccessGroup', items: dataAccessItems.map(item => ({ ...item })) });
  groups.push({ groupLabel: '库表纳管', groupLabelKey: 'menu.tableOnboardingGroup', items: [...tableOnboardingItems.map(item => ({ ...item })), ...tableOnboardingPluginItems] });
  groups.push({ groupLabel: '数据维护', groupLabelKey: 'menu.dataMaintenanceGroup', items: [...dataMaintenanceItems.map(item => ({ ...item })), ...dataMaintenancePluginItems] });
  groups.push({ groupLabel: '版本维护', groupLabelKey: 'menu.versionMaintenanceGroup', items: versionMaintenanceItems.map(item => ({ ...item })) });
  groups.push({ groupLabel: '数据回退', groupLabelKey: 'menu.dataRollbackGroup', items: dataRollbackItems.map(item => ({ ...item })) });
  if (tableManagementItems.length > 0) {
    groups.push({ groupLabel: '库表管理', groupLabelKey: 'menu.tableManagementGroup', items: tableManagementItems });
  }
  groups.push({ groupLabel: '日志审计', groupLabelKey: 'menu.logAuditGroup', items: [...logAuditItems.map(item => ({ ...item })), ...logAuditPluginItems] });
  if (automationNotificationItems.length > 0) {
    groups.push({ groupLabel: '自动化与通知', groupLabelKey: 'menu.automationNotificationGroup', items: automationNotificationItems });
  }
  groups.push({
    groupLabel: '系统设置',
    groupLabelKey: 'menu.systemSettingGroup',
    items: [
      ...systemSettingItems.map(item => ({ ...item })),
      ...systemSettingPluginItems,
      ...systemSettingTailItems.map(item => ({ ...item })),
    ],
  });

  return groups;
}

// ── Fill / Manage workbenches (project+folder driven, point at existing routes) ──

function buildFillMenu(): MenuGroup[] {
  return [{
    groupLabel: '我的填报',
    groupLabelKey: 'menu.fillGroup',
    items: [
      { key: '/', icon: <HomeOutlined />, labelKey: 'menu.dashboard' },
      { key: '/form-fill', icon: <FormOutlined />, labelKey: 'menu.myFilling' },
      { key: '/form-fill/batch', icon: <TableOutlined />, labelKey: 'menu.batchFill' },
    ],
  }];
}

function buildManageMenu(can: (action: string) => boolean): MenuGroup[] {
  const formItems: MenuItem[] = [
    { key: '/', icon: <HomeOutlined />, labelKey: 'menu.dashboard' },
  ];
  if (can('manage_form')) {
    formItems.push({ key: '/form-design', icon: <ProfileOutlined />, labelKey: 'menu.formDesign' });
    formItems.push({ key: '/form-fill', icon: <FormOutlined />, labelKey: 'menu.formManage' });
    formItems.push({ key: '/form-fill/batch', icon: <TableOutlined />, labelKey: 'menu.batchFill' });
  }
  const groups: MenuGroup[] = [
    { groupLabel: '填报管理', groupLabelKey: 'menu.manageFormGroup', items: formItems },
  ];
  if (can('approve')) {
    groups.push({
      groupLabel: '审查与审批',
      groupLabelKey: 'menu.reviewApprovalGroup',
      items: [
        { key: '/review', icon: <SafetyCertificateOutlined />, labelKey: 'menu.dataReviewBoard' },
        { key: '/fill-approval', icon: <AuditOutlined />, labelKey: 'menu.fillApproval' },
      ],
    });
  }
  return groups;
}

export interface WorkbenchMenuParams {
  role: string;
  effectiveActions: string[];
  loadedPlugins: PluginStatus[];
}

/** Project the shared model into the menu for the active workbench. Pure function. */
export function buildWorkbenchMenu(mode: WorkbenchMode, params: WorkbenchMenuParams): MenuGroup[] {
  if (mode === 'ops') return buildOpsMenuGroups(params.loadedPlugins);
  const isAdmin = params.role === 'superadmin' || params.role === 'admin';
  const can = (action: string) => isAdmin || params.effectiveActions.includes(action);
  return mode === 'manage' ? buildManageMenu(can) : buildFillMenu();
}
