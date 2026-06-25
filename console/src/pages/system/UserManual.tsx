import { useEffect, useState } from 'react';
import { Card, Row, Col, Typography, Space, Tag } from 'antd';
import { BookOutlined, TeamOutlined, OrderedListOutlined, BulbOutlined } from '@ant-design/icons';
import { MANUAL_SECTIONS } from './manualContent';

const { Title, Paragraph, Text } = Typography;

// 使用手册:左侧粘性目录 + 右侧分节内容(原生 antd 渲染,内容见 manualContent.ts)。
// 自研轻量目录(不用 antd Anchor:其内置点击滚动在 AppShell 的 window 滚动布局下不生效)。
export default function UserManual() {
  const [activeKey, setActiveKey] = useState(MANUAL_SECTIONS[0]?.key);

  // 滚动联动高亮:取最后一个标题已越过阈值的小节。
  useEffect(() => {
    const onScroll = () => {
      const threshold = 120;
      let cur = MANUAL_SECTIONS[0]?.key;
      for (const s of MANUAL_SECTIONS) {
        const el = document.getElementById(s.key);
        if (el && el.getBoundingClientRect().top <= threshold) cur = s.key;
      }
      setActiveKey(cur);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const jump = (key: string) => {
    // 即时跳转:配合各小节 Card 的 scrollMarginTop 留出顶部间距。
    document.getElementById(key)?.scrollIntoView({ block: 'start' });
  };

  return (
    <Row gutter={16} align="top" wrap>
      {/* 左侧目录 */}
      <Col flex="220px" style={{ minWidth: 0 }}>
        <div style={{ position: 'sticky', top: 20 }}>
          <div style={{ fontSize: 12, color: 'rgba(0,0,0,0.45)', margin: '0 0 8px 12px' }}>目录</div>
          {MANUAL_SECTIONS.map((s, i) => {
            const active = activeKey === s.key;
            return (
              <div
                key={s.key}
                onClick={() => jump(s.key)}
                style={{
                  cursor: 'pointer',
                  padding: '6px 12px',
                  fontSize: 13,
                  lineHeight: 1.5,
                  borderInlineStart: `2px solid ${active ? '#2f7cff' : 'transparent'}`,
                  color: active ? '#2f7cff' : 'rgba(0,0,0,0.75)',
                  fontWeight: active ? 600 : 400,
                  background: active ? 'rgba(47,124,255,0.06)' : 'transparent',
                  borderRadius: '0 6px 6px 0',
                }}
              >
                {i + 1}. {s.title}
              </div>
            );
          })}
        </div>
      </Col>

      {/* 右侧内容 */}
      <Col flex="auto" style={{ minWidth: 0 }}>
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Card>
            <Space align="center" wrap>
              <BookOutlined style={{ fontSize: 20, color: '#2f7cff' }} />
              <Title level={4} style={{ margin: 0 }}>使用手册</Title>
              <Tag color="blue">智能数据填报管理平台</Tag>
            </Space>
            <Paragraph type="secondary" style={{ margin: '10px 0 0' }}>
              本手册按平台功能模块整理,覆盖「登录与角色 → 项目空间 → 数据管理 → 填报管理 → 批量导入 → 任务 → 审批 → 通知与 AI → 日志/备份/系统设置」的操作要点。左侧目录可快速跳转。如界面与说明不一致,以实际页面为准。
            </Paragraph>
          </Card>

          {MANUAL_SECTIONS.map((s, i) => (
            <Card key={s.key} id={s.key} style={{ scrollMarginTop: 16 }}>
              <Title level={4} style={{ marginTop: 0 }}>{i + 1}. {s.title}</Title>
              <Paragraph>{s.intro}</Paragraph>

              <Title level={5}><TeamOutlined style={{ marginInlineEnd: 8 }} />适用角色</Title>
              <Paragraph style={{ whiteSpace: 'pre-line', marginBottom: 20 }}>{s.roles}</Paragraph>

              <Title level={5}><OrderedListOutlined style={{ marginInlineEnd: 8 }} />操作步骤</Title>
              <ol style={{ paddingInlineStart: 22, marginBottom: s.tips.length ? 20 : 0 }}>
                {s.steps.map((step, j) => (
                  <li key={j} style={{ marginBottom: 8, lineHeight: 1.7 }}>{step}</li>
                ))}
              </ol>

              {s.tips.length > 0 && (
                <div style={{ background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 8, padding: '12px 16px' }}>
                  <Text strong><BulbOutlined style={{ marginInlineEnd: 8, color: '#d48806' }} />注意事项</Text>
                  <ul style={{ paddingInlineStart: 22, margin: '8px 0 0' }}>
                    {s.tips.map((tip, j) => (
                      <li key={j} style={{ marginBottom: 6, lineHeight: 1.7 }}>{tip}</li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
          ))}
        </Space>
      </Col>
    </Row>
  );
}
