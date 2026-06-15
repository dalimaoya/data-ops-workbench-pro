import type { CSSProperties, ReactNode } from 'react';

interface PageToolbarProps {
  children: ReactNode;
  style?: CSSProperties;
}

export default function PageToolbar({ children, style }: PageToolbarProps) {
  return (
    <div
      style={{
        display: 'flex',
        gap: 12,
        flexWrap: 'wrap',
        alignItems: 'center',
        marginBottom: 16,
        ...style,
      }}
    >
      {children}
    </div>
  );
}
