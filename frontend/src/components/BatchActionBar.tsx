import type { CSSProperties, ReactNode } from 'react';
import { Button, Space, Typography } from 'antd';
import PageToolbar from './PageToolbar';

const { Text } = Typography;

interface BatchActionBarProps {
  selectedCount: number;
  label?: ReactNode;
  actions?: ReactNode;
  onClear?: () => void;
  clearText?: ReactNode;
  visible?: boolean;
  style?: CSSProperties;
}

export default function BatchActionBar({
  selectedCount,
  label,
  actions,
  onClear,
  clearText = '取消选择',
  visible,
  style,
}: BatchActionBarProps) {
  if (visible === false || (visible === undefined && selectedCount <= 0)) return null;

  return (
    <PageToolbar
      style={{
        marginBottom: 12,
        padding: '8px 12px',
        border: '1px solid #d6e4ff',
        background: '#f5f9ff',
        borderRadius: 6,
        ...style,
      }}
    >
      <Text strong>{label ?? `已选择 ${selectedCount} 项`}</Text>
      {actions && <Space wrap size={8}>{actions}</Space>}
      {onClear && (
        <Button size="small" type="link" onClick={onClear}>
          {clearText}
        </Button>
      )}
    </PageToolbar>
  );
}
