import type { ReactNode } from 'react';
import { Drawer, Typography } from 'antd';
import type { DrawerProps } from 'antd';

const { Text } = Typography;

export const DETAIL_DRAWER_WIDTH = 980;
export const WIDE_DETAIL_DRAWER_WIDTH = 1100;

interface DetailDrawerProps extends DrawerProps {
  subtitle?: ReactNode;
  actions?: ReactNode;
}

export default function DetailDrawer({
  title,
  subtitle,
  actions,
  extra,
  styles,
  width = DETAIL_DRAWER_WIDTH,
  children,
  ...props
}: DetailDrawerProps) {
  const objectStyles = typeof styles === 'function' ? undefined : styles;

  return (
    <Drawer
      width={width}
      title={(
        <div style={{ minWidth: 0 }}>
          <div>{title}</div>
          {subtitle && (
            <Text type="secondary" style={{ display: 'block', fontSize: 12, lineHeight: 1.6 }}>
              {subtitle}
            </Text>
          )}
        </div>
      )}
      extra={actions ?? extra}
      styles={typeof styles === 'function' ? styles : {
        ...objectStyles,
        body: {
          padding: 24,
          ...objectStyles?.body,
        },
      }}
      {...props}
    >
      {children}
    </Drawer>
  );
}
