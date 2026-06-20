import type { ReactNode } from 'react';

// 蓝色渐变 hero 横幅(吸收自设计稿):navy→cyan 渐变 + 网格叠层 + 标题/副标题/徽标。
export function Hero({ title, subtitle, extra }: { title: ReactNode; subtitle?: ReactNode; extra?: ReactNode }) {
  return (
    <div style={{
      position: 'relative', overflow: 'hidden', borderRadius: 18, padding: '22px 24px', color: '#fff',
      background: 'radial-gradient(circle at 80% 18%,rgba(103,232,249,.22),transparent 32%),linear-gradient(135deg,#0d3d8f 0%,#145bd5 46%,#0b83a5 100%)',
      boxShadow: '0 16px 38px rgba(22,74,153,.22)',
    }}>
      <div style={{
        position: 'absolute', inset: 0, pointerEvents: 'none',
        backgroundImage: 'linear-gradient(90deg,rgba(255,255,255,.08) 1px,transparent 1px),linear-gradient(rgba(255,255,255,.07) 1px,transparent 1px)',
        backgroundSize: '34px 34px',
        WebkitMaskImage: 'linear-gradient(100deg,rgba(0,0,0,.25),rgba(0,0,0,.7))',
        maskImage: 'linear-gradient(100deg,rgba(0,0,0,.25),rgba(0,0,0,.7))',
      }} />
      <div style={{ position: 'relative' }}>
        <h2 style={{ margin: 0, fontSize: 22, fontWeight: 800, letterSpacing: '.2px' }}>{title}</h2>
        {subtitle && <p style={{ margin: '10px 0 14px', color: '#d8ebff', fontSize: 13, lineHeight: 1.7, maxWidth: 820 }}>{subtitle}</p>}
        {extra && <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>{extra}</div>}
      </div>
    </div>
  );
}
