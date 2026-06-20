import { useEffect, useState } from 'react';
import { Row, Col, Card, Statistic, Space, Button, Typography, Divider } from 'antd';
import {
  DatabaseOutlined, TableOutlined, FormOutlined, ScheduleOutlined,
  WarningOutlined, ArrowRightOutlined, ExportOutlined, ImportOutlined, SyncOutlined,
} from '@ant-design/icons';
import { BarChart, Bar, XAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { fetchDashboard } from '../../api';
import type { DashboardStats } from '../../api/types';
import { Hero } from '../../components/Hero';
import { KpiCard } from '../../components/KpiCard';
import { FlowSteps } from '../../components/FlowSteps';
import { Pill } from '../../components/Pill';

const trend = [
  { d: '周一', v: 6 }, { d: '周二', v: 9 }, { d: '周三', v: 4 },
  { d: '周四', v: 12 }, { d: '周五', v: 8 }, { d: '周六', v: 2 }, { d: '周日', v: 5 },
];

const FLOW = [
  { name: '接入数据源', note: '多库连接、在线检测、权限隔离' },
  { name: '纳管库表', note: '字段别名、口径备注、结构校验' },
  { name: '设计表单', note: '回写业务表 / 平台采集 / 新建表' },
  { name: '任务下发', note: '部门、周期、催办与完成率' },
  { name: '审核回写', note: '差异预览、备份、回退、审计' },
];

export default function Overview() {
  const { currentProjectId, current } = useProject();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (currentProjectId) {
      setStats(null);
      fetchDashboard(currentProjectId).then(setStats);
    }
  }, [currentProjectId]);

  const cards = [
    { title: '数据源', value: stats?.datasource_count, icon: <DatabaseOutlined />, to: '/data/datasources', spark: [4, 6, 5, 7, 6], foot: '已接入数据源' },
    { title: '纳管表', value: stats?.table_count, icon: <TableOutlined />, to: '/data/tables', spark: [5, 8, 6, 9, 11], foot: '跨库纳管' },
    { title: '填报表单', value: stats?.form_count, icon: <FormOutlined />, to: '/filling/forms', spark: [3, 4, 4, 6, 5], foot: '单据 + 台账' },
    { title: '任务', value: stats?.task_count, icon: <ScheduleOutlined />, to: '/tasks', spark: [2, 3, 5, 4, 6], foot: '运行中任务' },
    { title: '结构异常', value: stats?.structure_abnormal, icon: <WarningOutlined />, to: '/data/tables', spark: [1, 0, 2, 1, 0], foot: '待同步字段' },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Hero
        title="把 Excel 式填报纳入受控数据回写链路"
        subtitle="统一管理数据源、库表、表单、任务与审核回写,实时呈现填报进度、结构风险、回写安全与审计留痕。"
        extra={<>
          <Pill tone="dark">当前项目：{current?.project_name ?? '—'}</Pill>
          <Pill tone="dark">写前备份 · 差异预览 · 操作审计已启用</Pill>
        </>}
      />

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
        {cards.map((c) => (
          <KpiCard
            key={c.title}
            title={c.title}
            value={c.value}
            icon={c.icon}
            foot={c.foot}
            spark={c.spark}
            loading={!stats}
            onClick={() => navigate(c.to)}
          />
        ))}
      </div>

      <Row gutter={16}>
        <Col span={15}>
          <Card title="近 7 日回写趋势" size="small">
            <div style={{ height: 240 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={trend} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="ovBar" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#2f7cff" />
                      <stop offset="100%" stopColor="#0ea5b7" />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e3edf9" />
                  <XAxis dataKey="d" tickLine={false} axisLine={false} />
                  <Tooltip cursor={{ fill: 'rgba(31,100,232,0.06)' }} />
                  <Bar dataKey="v" name="回写次数" fill="url(#ovBar)" radius={[8, 8, 4, 4]} barSize={30} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </Col>
        <Col span={9}>
          <Card title="今日动态" size="small" style={{ height: '100%' }}>
            <Row gutter={16}>
              <Col span={8}><Statistic title={<Space size={4}><ExportOutlined />导出</Space>} value={stats?.today_export ?? 0} /></Col>
              <Col span={8}><Statistic title={<Space size={4}><ImportOutlined />导入</Space>} value={stats?.today_import ?? 0} /></Col>
              <Col span={8}><Statistic title={<Space size={4}><SyncOutlined />回写</Space>} value={stats?.today_writeback ?? 0} /></Col>
            </Row>
            <Divider style={{ margin: '16px 0' }} />
            <Space orientation="vertical" style={{ width: '100%' }} size={8}>
              <Button block icon={<DatabaseOutlined />} onClick={() => navigate('/data/datasources')}>接入数据源 <ArrowRightOutlined /></Button>
              <Button block icon={<TableOutlined />} onClick={() => navigate('/data/tables')}>库表纳管 <ArrowRightOutlined /></Button>
              <Button block type="primary" icon={<FormOutlined />} onClick={() => navigate('/filling/forms')}>设计填报表单 <ArrowRightOutlined /></Button>
            </Space>
          </Card>
        </Col>
      </Row>

      <Card size="small" title={<Space><Typography.Text strong>数据填报闭环</Typography.Text><Typography.Text type="secondary" style={{ fontSize: 12 }}>项目数据从接入到回写的运行链路</Typography.Text></Space>}>
        <FlowSteps steps={FLOW} />
      </Card>
    </Space>
  );
}
