import { Routes, Route, Navigate } from 'react-router-dom';
import { lazy, Suspense, type ReactNode } from 'react';
import { Skeleton } from 'antd';
import AppShell from './app/AppShell';
import LoginPage from './pages/LoginPage';
import { useAuth } from './context/AuthContext';
import Overview from './pages/project-space/Overview';
import ProjectList from './pages/project-space/ProjectList';
import DatasourceList from './pages/data/DatasourceList';
import TableManagement from './pages/data/TableManagement';
import TableDetail from './pages/data/TableDetail';
import TableDataView from './pages/data/TableDataView';
import FormList from './pages/filling/FormList';
import FillWorkbench from './pages/filling/FillWorkbench';
import RecordList from './pages/filling/RecordList';
import TaskList from './pages/tasks/TaskList';
import CapabilityManagement from './pages/system/CapabilityManagement';
import DepartmentManagement from './pages/approval/DepartmentManagement';
import ApprovalFlowList from './pages/approval/ApprovalFlowList';
import ApprovalTodo from './pages/approval/ApprovalTodo';
import ApprovalOverview from './pages/approval/ApprovalOverview';
import LogManagement from './pages/logs/LogManagement';
import VersionRollback from './pages/data/VersionRollback';
import StructureCheck from './pages/data/StructureCheck';

// 全屏表单设计器:AppShell 外的独立路由,懒加载(隔离 @dnd-kit 包,不拖累其它路由)。
const FormDesignerPage = lazy(() => import('./pages/filling/designer/FormDesignerPage'));

function RequireAuth({ children }: { children: ReactNode }) {
  const { token } = useAuth();
  return token ? <>{children}</> : <Navigate to="/login" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/filling/forms/:id/design" element={<RequireAuth><Suspense fallback={<Skeleton active style={{ padding: 24 }} />}><FormDesignerPage /></Suspense></RequireAuth>} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<Navigate to="/project-space/overview" replace />} />
        <Route path="/project-space/overview" element={<Overview />} />
        <Route path="/project-space/projects" element={<ProjectList />} />
        <Route path="/data/datasources" element={<DatasourceList />} />
        <Route path="/data/tables" element={<TableManagement />} />
        <Route path="/data/tables/:id" element={<TableDetail />} />
        <Route path="/data/tables/:id/data" element={<TableDataView />} />
        <Route path="/data/structure-check" element={<StructureCheck />} />
        <Route path="/data/rollback" element={<VersionRollback />} />
        <Route path="/filling/forms" element={<FormList />} />
        <Route path="/filling/workbench" element={<FillWorkbench />} />
        <Route path="/filling/records" element={<RecordList />} />
        <Route path="/tasks" element={<TaskList />} />
        <Route path="/system/capabilities" element={<CapabilityManagement />} />
        <Route path="/approval/departments" element={<DepartmentManagement />} />
        <Route path="/approval/flows" element={<ApprovalFlowList />} />
        <Route path="/approval/todo" element={<ApprovalTodo />} />
        <Route path="/approval/overview" element={<ApprovalOverview />} />
        <Route path="/logs" element={<LogManagement />} />
        <Route path="*" element={<Navigate to="/project-space/overview" replace />} />
      </Route>
    </Routes>
  );
}
