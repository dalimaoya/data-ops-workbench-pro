import type { ReactNode } from 'react';
import { Space, Typography } from 'antd';

const { Title, Text } = Typography;

interface PageHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}

export default function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        gap: 16,
        alignItems: 'flex-start',
        marginBottom: 16,
      }}
    >
      <div style={{ minWidth: 0 }}>
        <Title level={3} style={{ marginTop: 0, marginBottom: description ? 4 : 0 }}>
          {title}
        </Title>
        {description && (
          <Text type="secondary" style={{ display: 'block', lineHeight: 1.6 }}>
            {description}
          </Text>
        )}
      </div>
      {actions && (
        <Space wrap style={{ flexShrink: 0 }}>
          {actions}
        </Space>
      )}
    </div>
  );
}
