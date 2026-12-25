import { comparisonRadar, radarPoints } from "./radarModel";

function point(index, total, radius) {
  const angle = 2 * Math.PI * index / total - Math.PI / 2;
  return { x: 120 + Math.cos(angle) * radius, y: 120 + Math.sin(angle) * radius };
}

export function ComparisonRadar({ item, label }) {
  const model = comparisonRadar(item);
  if (!model) return <section className="comparison-radar-card"><h5>{label}</h5><p>No saved assessment to visualize.</p></section>;
  const { rows, originalComplete, adjustedComplete } = model;
  const drawable = rows.length >= 3;
  const hasOverrides = rows.some(row => row.overridden);
  const showEffective = hasOverrides && adjustedComplete;
  return <section className="comparison-radar-card" aria-label={`Competency visualization for ${label}`}>
    <h5>{label}</h5>
    <p>Captured framework revision {item.assessment.competency_revision}. Values are out of 100; weights are shown separately.</p>
    {!drawable ? <p>At least three captured competencies are needed for a radar chart.</p> : <>
      {!originalComplete && <p>Original AI chart unavailable: at least one score is missing.</p>}
      {hasOverrides && !adjustedComplete && <p>Effective score chart unavailable: at least one score is missing.</p>}
      {!hasOverrides && <p>No manual overrides; effective scores match the original AI scores.</p>}
      {(originalComplete || showEffective) && <>
        <p><span className="radar-key-original">Solid: original AI</span>{hasOverrides && <> · <span className="radar-key-adjusted">Dashed: effective score (original unless overridden)</span></>}. The outer ring is 100 and the centre is 0.</p>
        <svg className="comparison-radar" viewBox="0 0 240 240" aria-hidden="true" focusable="false">
          {[25, 50, 75, 100].map(level => <polygon className="radar-grid" key={level} points={radarPoints(rows.map(() => level))} />)}
          {rows.map((row, index) => { const end = point(index, rows.length, 90); const text = point(index, rows.length, 106); return <g key={row.name}>
            <line className="radar-axis" x1="120" y1="120" x2={end.x} y2={end.y} />
            <text className="radar-index" x={text.x} y={text.y} textAnchor="middle" dominantBaseline="central">{index + 1}</text>
          </g>; })}
          {originalComplete && <polygon className="radar-original" points={radarPoints(rows.map(row => row.original))} />}
          {showEffective && <polygon className="radar-adjusted" points={radarPoints(rows.map(row => row.adjusted))} />}
          {originalComplete && rows.map((row, index) => { const p = point(index, rows.length, 90 * row.original / 100); return <circle className="radar-original-point" key={`o${index}`} cx={p.x} cy={p.y} r="3" />; })}
          {showEffective && rows.map((row, index) => { const p = point(index, rows.length, 90 * row.adjusted / 100); return <circle className="radar-adjusted-point" key={`a${index}`} cx={p.x} cy={p.y} r="2" />; })}
        </svg>
      </>}
    </>}
    <table className="radar-values"><caption>Captured scores for {label}</caption><thead><tr><th scope="col">Axis and competency</th><th scope="col">Weight</th><th scope="col">Original AI</th><th scope="col">Effective score (original unless overridden)</th></tr></thead><tbody>
      {rows.map((row, index) => <tr key={row.name}><th scope="row">{index + 1}. {row.name}</th><td>{row.weight}%</td><td>{row.original === null ? "Not available" : `${row.original} / 100`}</td><td>{row.adjusted === null ? "Not available" : `${row.adjusted} / 100`}{row.overridden ? " (manual override)" : " (no override)"}</td></tr>)}
    </tbody></table>
  </section>;
}
