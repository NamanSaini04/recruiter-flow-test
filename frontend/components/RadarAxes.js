// Chart geometry stays aligned with radarPoints. The adjacent accessible table
// retains full names when the chart abbreviates long or densely spaced labels.
export function RadarAxes({ axes }) {
  const limit = axes.length <= 5 ? 12 : 6;
  const segmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter(undefined, {granularity:"grapheme"}) : null;
  return axes.map((axis, index) => {
    const angle = 2 * Math.PI * index / axes.length - Math.PI / 2;
    const x = Math.cos(angle), y = Math.sin(angle);
    const characters = segmenter ? Array.from(segmenter.segment(axis.name), item => item.segment) : Array.from(axis.name);
    const name = characters.length > limit ? `${characters.slice(0, limit - 1).join("")}…` : axis.name;
    const text = `${index + 1} ${name}`;
    return <g key={axis.name}>
      <line className="radar-axis" x1="120" y1="120" x2={120 + x * 90} y2={120 + y * 90} />
      <text className="radar-index" x={120 + x * 105} y={120 + y * 105}
        textAnchor={x > 0.25 ? "start" : x < -0.25 ? "end" : "middle"} dominantBaseline="central"
        textLength={Array.from(text).length >= 13 ? 60 : undefined} lengthAdjust="spacingAndGlyphs">{text}</text>
    </g>;
  });
}
