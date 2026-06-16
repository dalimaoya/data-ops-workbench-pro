import { Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import { ConfigProvider, Spin, Result, Button } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import enUS from 'antd/locale/en_US';
import { useTranslation } from 'react-i18next';
import { themeConfig } from './styles/theme';
import { useAuth } from './context/AuthContext';
import { ProjectProvider, useProjectContext } from './context/ProjectContext';
import { WorkbenchProvider } from './context/WorkbenchContext';
import { DatasourceOnlineProvider } from './context/DatasourceOnlineContext';
import MainLayout from './layouts/MainLayout';
import Loading from './pages/Loading';
import Login from './pages/Login';
import AuthCallback from './pages/auth/AuthCallback';
import Home from './pages/Home';
import DatasourceList from './pages/datasource/DatasourceList';
import DatasourceForm from './pages/datasource/DatasourceForm';
import TableConfigList from './pages/table-config/TableConfigList';
import TableConfigCreate from './pages/table-config/TableConfigCreate';
import TableConfigDetail from './pages/table-config/TableConfigDetail';
import FieldConfigPage from './pages/table-config/FieldConfigPage';
import MaintenanceList from './pages/data-maintenance/MaintenanceList';
import FormFillPage from './pages/form-fill/FormFillPage';
import BatchFillPage from './pages/form-fill/BatchFillPage';
import FormDesignerPage from './pages/form-design/FormDesignerPage';
import ReviewDashboardPage from './pages/review/ReviewDashboardPage';
import FillApprovalPage from './pages/fill-approval/FillApprovalPage';
import LicensePage from './pages/license/LicensePage';
import DataBrowse from './pages/data-maintenance/DataBrowse';
import ImportPage from './pages/data-maintenance/ImportPage';
import DiffPreview from './pages/data-maintenance/DiffPreview';
import DataScenePage from './pages/data-scene/DataScenePage';
import LogCenter from './pages/log-center/LogCenter';
import VersionRollback from './pages/version-rollback/VersionRollback';
import UserManagement from './pages/user-management/UserManagement';
import ProjectPermissionsPage from './pages/project-permissions/ProjectPermissionsPage';
import ApprovalCenter from './pages/approval-center/ApprovalCenter';
import About from './pages/About';
import AIConfigPage from './pages/ai-config/AIConfigPage';
import PlatformBackup from './pages/platform-backup/PlatformBackup';
import DatabaseMaintenance from './pages/db-maintenance/DatabaseMaintenance';
import HealthCheckPage from './pages/health-check/HealthCheckPage';
import SmartImportPage from './pages/smart-import/SmartImportPage';
import SchedulerPage from './pages/scheduler/SchedulerPage';
import DbManagerPage from './pages/db-manager/DbManagerPage';
import DataComparePage from './pages/data-compare/DataComparePage';
import NotificationPushPage from './pages/notification-push/NotificationPushPage';
import SqlConsolePage from './pages/sql-console/SqlConsolePage';
import PluginCenterPage from './pages/plugin-center/PluginCenterPage';
import PluginGuard from './components/PluginGuard';

function RequireAuth({ children }: { children: React.JSX.Element }) {
  const { isAuthenticated, authReady } = useAuth();
  if (!authReady) {
    return <div style={{ minHeight: '100vh', display: 'flex', justifyContent: 'center', alignItems: 'center' }}><Spin size="large" /></div>;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function RequireRole({ roles, children }: { roles: string[]; children: React.JSX.Element }) {
  const { user } = useAuth();
  if (!user || (user.role !== 'superadmin' && !roles.includes(user.role))) {
    return <Navigate to="/" replace />;
  }
  return children;
}

function CenteredSpin() {
  return (
    <div style={{ minHeight: '60vh', display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
      <Spin size="large" />
    </div>
  );
}

// Shown when a non-admin lacks the required action on the current scope. An
// explicit panel (rather than a silent redirect to '/') tells the user exactly
// what is missing, so a fill click no longer "just bounces back to home".
function NoActionPermission() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  return (
    <Result
      status="403"
      title={t('guard.noPermission.title')}
      subTitle={t('guard.noPermission.subtitle')}
      extra={<Button type="primary" onClick={() => navigate('/')}>{t('guard.noPermission.back')}</Button>}
    />
  );
}

// Gate a route by folder action(s) from the current project scope. Admins bypass
// (their permission ceiling is unconditional). For others we MUST wait until
// permissions have resolved (permissionsReady) before judging access — otherwise
// the initial empty effectiveActions reads as "denied" and the route bounces to
// '/' on cold load. Once resolved, a genuine lack of permission renders an
// explicit panel instead of a silent redirect.
function RequireAction({ actions, children }: { actions: string[]; children: React.JSX.Element }) {
  const { user } = useAuth();
  const { hasProjectAction, permissionsReady, projectLoading, permissionLoading } = useProjectContext();
  const isAdmin = user?.role === 'superadmin' || user?.role === 'admin';
  if (isAdmin) {
    return children;
  }
  if (projectLoading || permissionLoading || !permissionsReady) {
    return <CenteredSpin />;
  }
  if (!actions.some(action => hasProjectAction(action))) {
    return <NoActionPermission />;
  }
  return children;
}

const antdLocaleMap: Record<string, typeof zhCN> = {
  zh: zhCN,
  en: enUS,
};

function App() {
  const { i18n } = useTranslation();
  const antdLocale = antdLocaleMap[i18n.language] || zhCN;

  return (
    <ConfigProvider locale={antdLocale} theme={themeConfig}>
      <Routes>
        <Route path="/loading" element={<Loading />} />
        <Route path="/login" element={<Login />} />
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route
          element={
            <RequireAuth>
              <ProjectProvider>
                <WorkbenchProvider>
                  <DatasourceOnlineProvider>
                    <MainLayout />
                  </DatasourceOnlineProvider>
                </WorkbenchProvider>
              </ProjectProvider>
            </RequireAuth>
          }
        >
          <Route path="/" element={<Home />} />
          <Route path="/datasource" element={<RequireRole roles={['admin']}><DatasourceList /></RequireRole>} />
          <Route path="/datasource/create" element={<RequireRole roles={['admin']}><DatasourceForm /></RequireRole>} />
          <Route path="/datasource/edit/:id" element={<RequireRole roles={['admin']}><DatasourceForm /></RequireRole>} />
          <Route path="/table-config" element={<RequireRole roles={['admin']}><TableConfigList /></RequireRole>} />
          <Route path="/table-config/create" element={<RequireRole roles={['admin']}><TableConfigCreate /></RequireRole>} />
          <Route path="/table-config/detail/:id" element={<RequireRole roles={['admin']}><TableConfigDetail /></RequireRole>} />
          <Route path="/table-config/fields/:id" element={<RequireRole roles={['admin']}><FieldConfigPage /></RequireRole>} />
          <Route path="/data-maintenance" element={<RequireRole roles={['admin', 'operator']}><MaintenanceList /></RequireRole>} />
          <Route path="/form-fill" element={<RequireAction actions={['fill', 'submit', 'manage_form']}><FormFillPage /></RequireAction>} />
          <Route path="/form-fill/batch" element={<RequireAction actions={['fill', 'submit', 'manage_form']}><BatchFillPage /></RequireAction>} />
          <Route path="/form-design" element={<RequireAction actions={['manage_form']}><FormDesignerPage /></RequireAction>} />
          <Route path="/review" element={<RequireAction actions={['approve', 'manage_form']}><ReviewDashboardPage /></RequireAction>} />
          <Route path="/fill-approval" element={<RequireAction actions={['approve']}><FillApprovalPage /></RequireAction>} />
          <Route path="/license" element={<RequireRole roles={['admin']}><LicensePage /></RequireRole>} />
          <Route path="/data-scene" element={<RequireRole roles={['admin']}><DataScenePage /></RequireRole>} />
          <Route path="/db-maintenance" element={<RequireRole roles={['admin', 'operator']}><DatabaseMaintenance /></RequireRole>} />
          <Route path="/data-maintenance/browse/:id" element={<RequireRole roles={['admin', 'operator']}><DataBrowse /></RequireRole>} />
          <Route path="/data-maintenance/import/:id" element={<RequireRole roles={['admin', 'operator']}><ImportPage /></RequireRole>} />
          <Route path="/data-maintenance/diff/:taskId" element={<RequireRole roles={['admin', 'operator']}><DiffPreview /></RequireRole>} />
          <Route path="/smart-import" element={<RequireRole roles={['admin', 'operator']}><PluginGuard pluginId="plugin-smart-import"><SmartImportPage /></PluginGuard></RequireRole>} />
          <Route path="/log-center" element={<RequireRole roles={['admin', 'operator']}><LogCenter /></RequireRole>} />
          <Route path="/version-rollback" element={<RequireRole roles={['admin', 'operator']}><VersionRollback /></RequireRole>} />
          <Route path="/approval-center" element={<RequireRole roles={['admin', 'operator']}><PluginGuard pluginId="plugin-approval"><ApprovalCenter /></PluginGuard></RequireRole>} />
          <Route path="/user-management" element={<RequireRole roles={['admin']}><UserManagement /></RequireRole>} />
          <Route path="/project-permissions" element={<RequireRole roles={['admin']}><ProjectPermissionsPage /></RequireRole>} />
          <Route path="/ai-config" element={<RequireRole roles={['admin']}><AIConfigPage /></RequireRole>} />
          <Route path="/health-check" element={<RequireRole roles={['admin']}><HealthCheckPage /></RequireRole>} />
          <Route path="/platform-backup" element={<RequireRole roles={['admin']}><PlatformBackup /></RequireRole>} />
          <Route path="/scheduler" element={<RequireRole roles={['admin']}><SchedulerPage /></RequireRole>} />
          <Route path="/db-manager" element={<RequireRole roles={['admin']}><DbManagerPage /></RequireRole>} />
          <Route path="/notify-push-config" element={<Navigate to="/notification-push" replace />} />
          <Route path="/data-trend" element={<Navigate to="/" replace />} />
          <Route path="/data-compare" element={<RequireRole roles={['admin', 'operator']}><PluginGuard pluginId="plugin-data-compare"><DataComparePage /></PluginGuard></RequireRole>} />
          <Route path="/template-market" element={<Navigate to="/" replace />} />
          <Route path="/webhook-config" element={<Navigate to="/notification-push" replace />} />
          <Route path="/notification-push" element={<RequireRole roles={['admin']}><PluginGuard pluginId="plugin-notification-push"><NotificationPushPage /></PluginGuard></RequireRole>} />
          <Route path="/sql-console" element={<RequireRole roles={['admin']}><SqlConsolePage /></RequireRole>} />
          <Route path="/plugin-center" element={<RequireRole roles={['superadmin']}><PluginCenterPage /></RequireRole>} />
          <Route path="/about" element={<About />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </ConfigProvider>
  );
}

export default App;
