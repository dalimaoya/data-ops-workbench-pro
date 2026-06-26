import {
  AppstoreOutlined, DatabaseOutlined, FormOutlined, ScheduleOutlined,
  FileTextOutlined, SettingOutlined, AuditOutlined, RobotOutlined, BellOutlined, CloudServerOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';

export interface NavLeaf {
  key: string; // 路由 path
  label: string;
}
export interface NavGroup {
  key: string;
  label: string;
  icon: ReactNode;
  disabled?: boolean;
  children?: NavLeaf[];
}

// 左侧导航:本期聚焦前 4 个模块;日志/系统设置占位但禁用。
export const NAV: NavGroup[] = [
  {
    key: 'project-space', label: '项目空间', icon: <AppstoreOutlined />,
    children: [
      { key: '/project-space/overview', label: '项目总览' },
      { key: '/project-space/projects', label: '项目列表' },
      { key: '/project-space/memory', label: 'AI 背景/记忆' },
    ],
  },
  {
    key: 'data', label: '数据管理', icon: <DatabaseOutlined />,
    children: [
      { key: '/data/datasources', label: '数据源管理' },
      { key: '/data/tables', label: '库表管理' },
      { key: '/data/structure-check', label: '结构巡检' },
      { key: '/data/rollback', label: '版本回退' },
    ],
  },
  {
    key: 'filling', label: '填报管理', icon: <FormOutlined />,
    children: [
      { key: '/filling/forms', label: '表单' },
      { key: '/filling/workbench', label: '填报工作台' },
      { key: '/filling/records', label: '填报记录' },
    ],
  },
  {
    key: 'tasks', label: '任务管理', icon: <ScheduleOutlined />,
    children: [
      { key: '/tasks', label: '任务列表' },
    ],
  },
  {
    key: 'approval', label: '审批管理', icon: <AuditOutlined />,
    children: [
      { key: '/approval/todo', label: '我的待办' },
      { key: '/approval/overview', label: '审批总览' },
      { key: '/approval/departments', label: '部门管理' },
      { key: '/approval/flows', label: '审批流程' },
    ],
  },
  { key: '/logs', label: '日志管理', icon: <FileTextOutlined /> },
  {
    key: 'notify', label: '通知管理', icon: <BellOutlined />,
    children: [
      { key: '/notifications', label: '我的通知' },
      { key: '/notify/push', label: '推送渠道' },
    ],
  },
  {
    key: 'smart-config', label: '智能配置', icon: <RobotOutlined />,
    children: [
      { key: '/smart-config/ai', label: 'AI 配置' },
    ],
  },
  { key: '/platform-backup', label: '平台备份', icon: <CloudServerOutlined /> },
  {
    key: 'settings', label: '系统设置', icon: <SettingOutlined />,
    children: [
      { key: '/system/users', label: '用户管理' },
      { key: '/system/roles', label: '角色管理' },
      { key: '/system/auth-config', label: '认证配置' },
      { key: '/system/capabilities', label: '能力开关' },
      { key: '/system/license', label: '授权管理' },
      { key: '/system/manual', label: '使用手册' },
      { key: '/system/about', label: '关于系统' },
    ],
  },
];

// 路由 path -> 页面标题/面包屑(用于 Header 标题)
export const TITLES: Record<string, string> = {
  '/project-space/overview': '项目总览',
  '/project-space/projects': '项目列表',
  '/project-space/memory': 'AI 背景 / 项目记忆',
  '/data/datasources': '数据源管理',
  '/data/tables': '库表管理',
  '/data/structure-check': '结构巡检',
  '/filling/forms': '表单管理',
  '/filling/workbench': '填报工作台',
  '/filling/records': '填报记录',
  '/tasks': '任务管理',
  '/approval/todo': '我的待办',
  '/approval/overview': '审批总览',
  '/approval/departments': '部门管理',
  '/approval/flows': '审批流程',
  '/notifications': '我的通知',
  '/notify/push': '推送渠道 / 订阅 / 日志',
  '/platform-backup': '平台备份',
  '/smart-config/ai': 'AI 配置',
  '/system/users': '用户管理',
  '/system/roles': '角色管理',
  '/system/auth-config': '认证配置',
  '/system/capabilities': '能力开关',
  '/system/license': '授权管理',
  '/system/manual': '使用手册',
  '/system/about': '关于系统',
};
