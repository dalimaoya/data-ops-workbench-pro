import type { ReactNode } from 'react';
import { Alert, Button, Descriptions, Space } from 'antd';

export interface ExecutionResultItem {
  label: ReactNode;
  value: ReactNode;
}

interface ExecutionResultContentProps {
  status?: 'success' | 'info' | 'warning' | 'error';
  message: ReactNode;
  description?: ReactNode;
  items?: ExecutionResultItem[];
  logText?: ReactNode;
  onViewLog?: () => void;
}

export default function ExecutionResultContent({
  status = 'success',
  message,
  description,
  items = [],
  logText = '查看审计日志',
  onViewLog,
}: ExecutionResultContentProps) {
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert type={status} showIcon message={message} description={description} />
      {items.length > 0 && (
        <Descriptions bordered size="small" column={1}>
          {items.map((item, index) => (
            <Descriptions.Item key={`${index}`} label={item.label}>
              {item.value}
            </Descriptions.Item>
          ))}
        </Descriptions>
      )}
      {onViewLog && (
        <Button type="primary" onClick={onViewLog}>
          {logText}
        </Button>
      )}
    </Space>
  );
}
