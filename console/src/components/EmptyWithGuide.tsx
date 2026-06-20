import type { ReactNode } from 'react';
import { Empty, Typography, Button } from 'antd';
import { Link } from 'react-router-dom';

interface Props {
  icon?: ReactNode;
  title: string;
  description?: string;
  ctaLabel?: string;
  ctaHref?: string;
  variant?: 'empty' | 'wait';
}

/**
 * 带引导的空状态(吸收自 smart-data-platform):空列表时给标题 + 说明 + 可选 CTA,
 * 比裸 <Empty> 更能引导用户下一步。
 */
export function EmptyWithGuide({ icon, title, description, ctaLabel, ctaHref, variant = 'empty' }: Props) {
  const image = icon ?? (variant === 'wait' ? Empty.PRESENTED_IMAGE_SIMPLE : Empty.PRESENTED_IMAGE_DEFAULT);
  return (
    <div style={{ padding: '40px 16px' }}>
      <Empty
        image={image}
        description={
          <div style={{ marginTop: 8 }}>
            <Typography.Text strong style={{ fontSize: 14 }}>{title}</Typography.Text>
            {description ? (
              <div><Typography.Text type="secondary" style={{ fontSize: 13 }}>{description}</Typography.Text></div>
            ) : null}
          </div>
        }
      >
        {ctaLabel && ctaHref ? (
          <Link to={ctaHref}><Button type="primary">{ctaLabel}</Button></Link>
        ) : null}
      </Empty>
    </div>
  );
}
