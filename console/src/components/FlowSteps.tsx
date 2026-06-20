// 步骤流(吸收自设计稿):带编号徽标 + 虚线连接的 N 步闭环展示。
export function FlowSteps({ steps }: { steps: { name: string; note: string }[] }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: `repeat(${steps.length},1fr)`, gap: 12 }}>
      {steps.map((s, i) => (
        <div key={i} style={{
          position: 'relative', border: '1px solid #d9e5f3', borderRadius: 14,
          background: 'linear-gradient(180deg,#fff,#f8fbff)', padding: 13, minHeight: 104,
          boxShadow: '0 7px 15px rgba(31,70,122,.04)',
        }}>
          {i < steps.length - 1 && (
            <div style={{ position: 'absolute', top: 26, right: -13, width: 13, borderTop: '1px dashed #abc0d8' }} />
          )}
          <div style={{ width: 25, height: 25, borderRadius: 9, background: '#eaf2ff', color: '#1f64e8', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 12, fontWeight: 850 }}>{i + 1}</div>
          <div style={{ fontWeight: 700, marginTop: 10 }}>{s.name}</div>
          <div style={{ fontSize: 12, color: '#66758a', marginTop: 5, lineHeight: 1.45 }}>{s.note}</div>
        </div>
      ))}
    </div>
  );
}
