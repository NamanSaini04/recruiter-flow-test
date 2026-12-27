// Chart geometry stays aligned with radarPoints. Long or dense labels use the
// numbered key in the adjacent accessible table instead of clipping or overlap.
export function RadarAxes({ axes }) {
  const showNames = axes.length <= 5;
  return axes.map((axis, index) => {
    const angle = 2 * Math.PI * index / axes.length - Math.PI / 2;
    const x = Math.cos(angle), y = Math.sin(angle);
    const text = showNames && Array.from(axis.name).length <= 12 ? `${index + 1} ${axis.name}` : String(index + 1);
    return <g key={axis.name}>
      <line className="radar-axis" x1="120" y1="120" x2={120 + x * 90} y2={120 + y * 90} />
      <text className="radar-index" x={120 + x * 105} y={120 + y * 105}
        textAnchor={x > 0.25 ? "start" : x < -0.25 ? "end" : "middle"} dominantBaseline="central"
        textLength={Array.from(text).length >= 13 ? 60 : undefined} lengthAdjust="spacingAndGlyphs">{text}</text>
    </g>;
  });
}
