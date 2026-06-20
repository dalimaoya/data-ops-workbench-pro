import { useEffect, useState } from 'react';
import { Row, Col, Card, Statistic, Space, Button, Typography, Skeleton, Divider } from 'antd';
import {
  DatabaseOutlined, TableOutlined, FormOutlined, ScheduleOutlined,
  WarningOutlined, ArrowRightOutlined, ExportOutlined, ImportOutlined, SyncOutlined,
} from '@ant-design/icons';
import { BarChart, Bar, XAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { useNavigate } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import { fetchDashboard } from '../../api';
import type { DashboardStats } from '../../api/types';

const trend = [
  { d: '周一', v: 6 }, { d: '周二', v: 9 }, { d: '周三', v: 4 },
  { d: '周四', v: 12 }, { d: '周五', v: 8 }, { d: '周六', v: 2 }, { d: '周日', v: 5 },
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
    { title: '数据源', value: stats?.datasource_count, icon: <DatabaseOutlined />, color: '#3b5bdb', to: '/data/datasources' },
    { title: '纳管表', value: stats?.table_count, icon: <TableOutlined />, color: '#0ca678', to: '/data/tables' },
    { title: '填报表单', value: stats?.form_count, icon: <FormOutlined />, color: '#f08c00', to: '/filling/forms' },
    { title: '任务', value: stats?.task_count, icon: <ScheduleOutlined />, color: '#7048e8', to: '/tasks' },
    { title: '结构异常', value: stats?.structure_abnormal, icon: <WarningOutlined />, color: '#e8590c', to: '/data/tables' },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Text type="secondary">
          项目维度总览 · 当前项目：<b style={{ color: 'rgba(0,0,0,0.85)' }}>{current?.project_name ?? '—'}</b>
        </Typography.Text>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
        {cards.map((c) => (
          <Card key={c.title} hoverable style={{ flex: '1 1 160px', minWidth: 160 }} styles={{ body: { padding: 18 } }} onClick={() => navigate(c.to)}>
            {stats ? (
              <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between' }}>
                <Statistic title={<span style={{ whiteSpace: 'nowrap' }}>{c.title}</span>} value={c.value} />
                <div style={{ fontSize: 26, color: c.color, opacity: 0.85 }}>{c.icon}</div>
              </div>
            ) : (
              <Skeleton active paragraph={false} title={{ width: '60%' }} />
            )}
          </Card>
        ))}
      </div>

      <Row gutter={16}>
        <Col span={15}>
          <Card title="近 7 日回写趋势" size="small">
            <div style={{ height: 240 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={trend} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="d" tickLine={false} axisLine={false} />
                  <Tooltip cursor={{ fill: 'rgba(59,91,219,0.06)' }} />
                  <Bar dataKey="v" name="回写次数" fill="#3b5bdb" radius={[4, 4, 0, 0]} barSize={28} />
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
    </Space>
  );
}
