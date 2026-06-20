import { Alert, Button } from 'antd';

interface Props {
  error: string;
  onRetry?: () => void;
  variant?: 'inline' | 'card';
}

/**
 * 页内错误兜底(吸收自 smart-data-platform W13.5)。
 * 命中场景:列表加载失败时,message.error 一闪即逝 + 表格仍空白 → 用户以为"页面点不开"。
 * 修法:catch 块 setError(msg),列表区三态渲染 loading → ErrorBlock → Empty → Table。
 * 例外:操作类 mutation(提交/删除/下发)仍用 message.error,不在此组件兜底范围。
 */
export function ErrorBlock({ error, onRetry, variant = 'inline' }: Props) {
  const padding = variant === 'card' ? '24px 16px' : '16px';
  return (
    <div style={{ padding }}>
      <Alert
        type="error"
        showIcon
        title="加载失败"
        description={error}
        action={onRetry ? <Button size="small" type="primary" onClick={onRetry}>重试</Button> : undefined}
      />
    </div>
  );
}
