import type { ReactNode } from 'react';
import { Card, Skeleton } from 'antd';

// KPI 卡(吸收自设计稿):icon-badge + 大数字 + 脚注 + 角落圆斑 + sparkline。
export function KpiCard({ title, value, icon, foot, spark, loading, onClick }: {
  title: ReactNode; value: ReactNode; icon?: ReactNode; foot?: ReactNode;
  spark?: number[]; loading?: boolean; onClick?: () => void;
}) {
  const max = spark && spark.length ? Math.max(...spark, 1) : 1;
  return (
    <Card hoverable={!!onClick} onClick={onClick}
      style={{ flex: '1 1 170px', minWidth: 170, overflow: 'hidden' }} styles={{ body: { padding: 16 } }}>
      <div style={{ position: 'relative', minHeight: 90 }}>
        <div style={{ position: 'absolute', right: -30, top: -34, width: 96, height: 96, borderRadius: '50%', background: 'rgba(31,100,232,.07)', pointerEvents: 'none' }} />
        {loading ? <Skeleton active paragraph={false} title={{ width: '70%' }} /> : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', color: '#66758a', fontSize: 13, position: 'relative' }}>
              <span style={{ whiteSpace: 'nowrap' }}>{title}</span>
              {icon && (
                <span style={{ width: 34, height: 34, borderRadius: 12, background: 'linear-gradient(135deg,#eef5ff,#fff)', border: '1px solid #d8e6f8', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#1f64e8', boxShadow: '0 6px 14px rgba(31,100,232,.09)' }}>{icon}</span>
              )}
            </div>
            <div style={{ fontSize: 30, fontWeight: 850, marginTop: 12, letterSpacing: '-.5px', position: 'relative' }}>{value ?? '—'}</div>
            {foot && <div style={{ marginTop: 8, fontSize: 12, color: '#66758a', position: 'relative' }}>{foot}</div>}
            {spark && spark.length > 0 && (
              <div style={{ position: 'absolute', right: 0, bottom: 0, display: 'flex', gap: 3, alignItems: 'flex-end', height: 26 }}>
                {spark.map((v, i) => (
                  <span key={i} style={{ width: 5, borderRadius: 4, height: `${Math.max(6, (v / max) * 26)}px`, background: 'linear-gradient(180deg,#99c2ff,#2f7cff)', opacity: 0.72 }} />
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
