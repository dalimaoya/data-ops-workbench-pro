import type { ReactNode } from 'react';

export type PillTone = 'blue' | 'green' | 'orange' | 'red' | 'gray' | 'cyan' | 'purple' | 'dark';

const TONES: Record<PillTone, { bg: string; color: string; border: string }> = {
  blue: { bg: '#eaf2ff', color: '#1f64e8', border: '#cfe0ff' },
  green: { bg: '#eaf8ef', color: '#138a3d', border: '#c7ebd4' },
  orange: { bg: '#fff5df', color: '#c77700', border: '#f8dfaa' },
  red: { bg: '#fff1f0', color: '#d92d20', border: '#ffd3cf' },
  gray: { bg: '#eef3f8', color: '#52657d', border: '#dbe4ef' },
  cyan: { bg: '#e7f8fb', color: '#087889', border: '#bfeaf0' },
  purple: { bg: '#f2ecff', color: '#6d28d9', border: '#ddd0ff' },
  dark: { bg: 'rgba(255,255,255,.12)', color: '#dbeafe', border: 'rgba(255,255,255,.2)' },
};

// 胶囊标签(吸收自设计稿):多色变体,用于展示型块(hero 徽标 / 状态等)。
export function Pill({ tone = 'blue', children }: { tone?: PillTone; children: ReactNode }) {
  const t = TONES[tone];
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 5, height: 23, padding: '0 9px',
      borderRadius: 999, fontSize: 12, fontWeight: 550, whiteSpace: 'nowrap',
      background: t.bg, color: t.color, border: `1px solid ${t.border}`,
    }}>{children}</span>
  );
}
