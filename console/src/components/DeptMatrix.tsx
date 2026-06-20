import { Button, Typography } from 'antd';
import { NotificationOutlined } from '@ant-design/icons';
import type { DeptProgress, DeptFillStatus } from '../api/types';

// 部门完成矩阵(吸收自设计稿):每部门一张卡,左侧状态色条 + 进度条 + 状态/填报人 + 行内动作。
const TONE: Record<DeptFillStatus, { bar: string; color: string; label: string; pct: number }> = {
  pending: { bar: '#cbd5e1', color: '#64748b', label: '未填报', pct: 0 },
  draft: { bar: '#f59e0b', color: '#c77700', label: '填写中', pct: 45 },
  submitted: { bar: '#1f64e8', color: '#1f64e8', label: '待审核', pct: 75 },
  approved: { bar: '#0ea5b7', color: '#087889', label: '已审核', pct: 90 },
  written_back: { bar: '#16a34a', color: '#138a3d', label: '已完成', pct: 100 },
  overdue: { bar: '#ef4444', color: '#d92d20', label: '逾期未交', pct: 10 },
};

export function DeptMatrix({ depts, onView, onRemind }: {
  depts: DeptProgress[];
  onView: (d: DeptProgress) => void;
  onRemind: (d: DeptProgress) => void;
}) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill,minmax(208px,1fr))', gap: 10 }}>
      {depts.map((d) => {
        const t = TONE[d.status] ?? TONE.pending;
        const done = d.status === 'written_back' || d.status === 'approved';
        return (
          <div key={d.folder_id} style={{
            position: 'relative', border: '1px solid #edf2f8', borderRadius: 14, paddingLeft: 15,
            background: 'linear-gradient(180deg,#fff,#fbfdff)', padding: '12px 13px 11px 15px',
            boxShadow: '0 6px 14px rgba(18,47,92,.045)', overflow: 'hidden',
          }}>
            <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: t.bar }} />
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <Typography.Text strong style={{ fontSize: 14 }} ellipsis={{ tooltip: d.folder_name }}>{d.folder_name}</Typography.Text>
              <span style={{ fontSize: 12, color: t.color, fontWeight: 600, whiteSpace: 'nowrap' }}>{t.label}</span>
            </div>
            <div style={{ height: 6, borderRadius: 999, background: '#e6eef8', overflow: 'hidden', margin: '10px 0 8px' }}>
              <div style={{ height: '100%', width: `${t.pct}%`, borderRadius: 999, background: 'linear-gradient(90deg,#2f7cff,#0ea5b7)' }} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }} ellipsis>
                {d.submitter ?? '—'}{d.submitted_at ? ` · ${d.submitted_at}` : ''}
              </Typography.Text>
              {done
                ? <Button size="small" type="link" style={{ padding: 0, height: 'auto', fontSize: 12 }} onClick={() => onView(d)}>查看</Button>
                : <Button size="small" type="link" style={{ padding: 0, height: 'auto', fontSize: 12 }} icon={<NotificationOutlined />} onClick={() => onRemind(d)}>催办</Button>}
            </div>
          </div>
        );
      })}
    </div>
  );
}
