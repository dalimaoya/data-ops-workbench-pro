import type { ReactNode } from 'react';
import { Alert, Descriptions, Space, Typography } from 'antd';

const { Text } = Typography;

export interface DangerConfirmItem {
  label: ReactNode;
  value: ReactNode;
}

interface DangerConfirmContentProps {
  message: ReactNode;
  description?: ReactNode;
  items?: DangerConfirmItem[];
  warnings?: ReactNode[];
  confirmText?: ReactNode;
  compact?: boolean;
}

export default function DangerConfirmContent({
  message,
  description,
  items = [],
  warnings = [],
  confirmText,
  compact = false,
}: DangerConfirmContentProps) {
  return (
    <Space
      direction="vertical"
      size={compact ? 8 : 12}
      style={{ width: compact ? 300 : '100%', maxWidth: '100%' }}
    >
      <Alert type="warning" showIcon message={message} description={description} />
      {items.length > 0 && (
        <Descriptions bordered size="small" column={1}>
          {items.map((item, index) => (
            <Descriptions.Item key={`${index}`} label={item.label}>
              {item.value}
            </Descriptions.Item>
          ))}
        </Descriptions>
      )}
      {warnings.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 20 }}>
          {warnings.map((warning, index) => (
            <li key={`${index}`}>{warning}</li>
          ))}
        </ul>
      )}
      {confirmText && <Text type="secondary">{confirmText}</Text>}
    </Space>
  );
}
