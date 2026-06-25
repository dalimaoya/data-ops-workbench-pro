import { useEffect, useState } from 'react';
import {
  Card, Space, Typography, Tag, Button, Descriptions, Table, App,
} from 'antd';
import {
  InfoCircleOutlined, SafetyCertificateOutlined, AppstoreOutlined,
  DatabaseOutlined, CodeOutlined, ReloadOutlined,
} from '@ant-design/icons';
import { checkUpdate } from '../../api';
import { errText } from '../../utils/err';

const { Title, Paragraph, Text, Link } = Typography;

// 本地兜底版本(version.txt 真源 = 5.4.2;后端 /auth/check-update 在线时覆盖)。
const FALLBACK_VERSION = '5.4.2';

// 当前模块清单(真源 = console/src/app/nav.tsx;此处一句话解释每个模块用途)。
const MODULES: { name: string; desc: string }[] = [
  { name: '项目空间', desc: '以项目隔离数据源/库表/表单/任务,项目总览看板 + AI 背景记忆' },
  { name: '数据管理', desc: '多源数据源接入、库表目录树纳管、跨源整表版本回退' },
  { name: '填报管理', desc: '自研表单设计器、填报工作台、多行 Excel 模板上传、填报记录' },
  { name: '任务管理', desc: '按项目/部门周期下发填报任务,进度跟踪与催办' },
  { name: '审批管理', desc: '非线性审批流(条件路由/并行会签/退回上一节点)、我的待办、部门管理' },
  { name: '日志管理', desc: '系统/写回/调度/导入/导出/字段变更全链路审计' },
  { name: '通知管理', desc: '站内通知 + 多渠道外部推送、订阅与推送日志' },
  { name: '智能配置', desc: 'AI 配置:智能填报、字段建议、校验清洗与纳管推荐' },
  { name: '平台备份', desc: '平台元数据备份与恢复' },
  { name: '系统设置', desc: '能力开关:超管统一启停非核心能力(与角色权限正交)' },
];

// 仍然准确的底座事实(从旧 systemInfoContent 校正后保留)。
const DATABASES: { name: string; versions: string; port: string }[] = [
  { name: 'MySQL', versions: '5.7+ / 8.0+', port: '3306' },
  { name: 'PostgreSQL', versions: '10+', port: '5432' },
  { name: 'SQL Server', versions: '2012+', port: '1433' },
  { name: 'Oracle', versions: '11g+', port: '1521' },
  { name: '达梦 DM', versions: 'DM8', port: '5236' },
  { name: '人大金仓 KingbaseES', versions: 'V8+', port: '54321' },
  { name: 'SQLite', versions: '3.x', port: '—' },
];

export default function AboutSystem() {
  const { message, modal } = App.useApp();
  const [version, setVersion] = useState(FALLBACK_VERSION);
  const [checking, setChecking] = useState(false);

  // 挂载时静默取一次当前版本(在线则覆盖兜底值)。
  useEffect(() => {
    checkUpdate()
      .then((r) => { if (r?.current_version) setVersion(r.current_version); })
      .catch(() => { /* 离线/无后端时保留兜底版本,不打扰用户 */ });
  }, []);

  const handleCheck = async () => {
    setChecking(true);
    try {
      const r = await checkUpdate();
      if (r.current_version) setVersion(r.current_version);
      if (r.has_update && r.latest_version) {
        modal.info({
          title: '发现新版本',
          content: (
            <Space orientation="vertical" size={4} style={{ marginTop: 8 }}>
              <Text>当前版本：v{r.current_version}</Text>
              <Text>最新版本：v{r.latest_version}</Text>
              {r.release_name && <Text>版本名称：{r.release_name}</Text>}
              {r.release_url && <Link href={r.release_url} target="_blank">前往下载页</Link>}
            </Space>
          ),
        });
      } else if (r.error) {
        message.warning(r.error);
      } else {
        message.success(`已是最新版本 v${r.current_version}`);
      }
    } catch (e) {
      message.error(errText(e));
    } finally {
      setChecking(false);
    }
  };

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {/* 头部:品牌 + 版本 + 检查更新 + 一句话定位 */}
      <Card>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Space align="center" wrap>
            <div style={{ width: 40, height: 40, borderRadius: 12, background: 'linear-gradient(145deg,#2f7cff,#0ea5b7)', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontWeight: 800, fontSize: 18 }}>填</div>
            <div>
              <Title level={4} style={{ margin: 0 }}>智能数据填报管理平台</Title>
              <Text type="secondary" style={{ fontSize: 12 }}>Smart Data Reporting Platform</Text>
            </div>
            <Tag color="blue" style={{ fontSize: 14, padding: '2px 12px', marginInlineStart: 8 }}>v{version}</Tag>
            <Button size="small" icon={<ReloadOutlined />} loading={checking} onClick={handleCheck}>检查更新</Button>
          </Space>
          <Paragraph style={{ margin: 0 }}>
            让政企非技术人员像用 Excel 一样,安全、规范、可追溯地完成数据填报;同时让数据运维在不碰数据库客户端的前提下安全修订结果表。
            两类场景共享一个底座:<Text strong>受控写入 + 写前自动备份 + 差异预览 + 版本回退 + 操作审计 + 能力开关</Text>。
          </Paragraph>
        </Space>
      </Card>

      {/* 概览 */}
      <Card title={<Space><InfoCircleOutlined />概览</Space>}>
        <Title level={5}>它是什么</Title>
        <ul style={{ paddingInlineStart: 20, marginBottom: 16 }}>
          <li>面向政企项目的智能数据填报与协作平台</li>
          <li>让非技术填报员零数据库知识也能规范上报数据</li>
          <li>让数据运维在不碰数据库客户端的前提下安全修订结果表</li>
          <li>可预演、可备份、可回退、可审计的受控数据作业平台</li>
        </ul>
        <Title level={5}>它不是什么</Title>
        <ul style={{ paddingInlineStart: 20, marginBottom: 24 }}>
          <li>不是全功能 SQL 开发平台或数据库 IDE(如 Navicat、DBeaver)</li>
          <li>不是 BI 分析与数据可视化平台</li>
          <li>不是通用低代码 / 表单搭建平台</li>
          <li>不是审批 OA 系统(虽内置完整的审批流引擎)</li>
        </ul>

        <Title level={5}><AppstoreOutlined style={{ marginInlineEnd: 8 }} />功能模块</Title>
        <Descriptions
          bordered
          column={1}
          size="small"
          style={{ marginBottom: 24 }}
          items={MODULES.map((m) => ({ key: m.name, label: m.name, children: m.desc }))}
        />

        <Title level={5}><DatabaseOutlined style={{ marginInlineEnd: 8 }} />支持的数据源</Title>
        <Table
          size="small"
          rowKey="name"
          pagination={false}
          style={{ marginBottom: 24 }}
          dataSource={DATABASES}
          columns={[
            { title: '数据库', dataIndex: 'name', render: (v: string) => <Text strong>{v}</Text> },
            { title: '版本', dataIndex: 'versions' },
            { title: '默认端口', dataIndex: 'port' },
          ]}
        />

        <Title level={5}><CodeOutlined style={{ marginInlineEnd: 8 }} />技术栈</Title>
        <Descriptions
          bordered
          column={1}
          size="small"
          style={{ marginBottom: 16 }}
          items={[
            { key: 'fe', label: '前端', children: 'React 19 + TypeScript + Ant Design 6 + Vite' },
            { key: 'be', label: '后端', children: 'Python FastAPI + SQLAlchemy 2.0 + Pydantic 2' },
            { key: 'db', label: '平台库', children: 'SQLite(平台元数据)+ 7 类业务数据源' },
            { key: 'auth', label: '鉴权', children: 'JWT + bcrypt' },
            { key: 'excel', label: 'Excel 引擎', children: 'openpyxl(模板导出 / 多行导入)' },
            { key: 'pack', label: '打包', children: 'Nuitka(单机 / 内网离线部署)' },
          ]}
        />

        <Paragraph type="secondary" style={{ margin: 0 }}>
          <SafetyCertificateOutlined style={{ marginInlineEnd: 6 }} />
          开源协议:AGPL-3.0
        </Paragraph>
      </Card>

      {/* 系统说明 */}
      <Card title={<Space><SafetyCertificateOutlined />系统说明</Space>}>
        <Descriptions
          bordered
          column={1}
          size="small"
          items={[
            {
              key: 'role', label: '账号角色',
              children: '五级账号角色体系:superadmin / admin / operator / filler(填报员)/ viewer,层级管理;能力开关与角色权限正交。',
            },
            {
              key: 'pipeline', label: '数据安全管线',
              children: '校验 → 差异预览 → 写前自动备份 → 受控回写 → 版本回退 → 操作留痕。不变量:所有真实数据变更可预演、可备份、可回退、可审计。',
            },
            {
              key: 'capability', label: '能力开关',
              children: '超管统一启停非核心能力;停用后该功能全平台隐藏、相关接口返 403(只挡功能,不动角色)。',
            },
            {
              key: 'audit', label: '审计与日志',
              children: '系统级日志中心:系统日志 / 写回日志 / 调度日志 / 导入 / 导出 / 字段变更,全链路可追溯。',
            },
            {
              key: 'deploy', label: '部署形态',
              children: '单机 / 内网离线部署;后端默认端口 9590,平台元数据存 SQLite,业务数据写回各自数据源。',
            },
          ]}
        />
      </Card>
    </Space>
  );
}
