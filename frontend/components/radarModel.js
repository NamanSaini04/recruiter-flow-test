// Plot captured competency values without treating missing values as zero.
// Each candidate retains their own framework; no cross-framework aggregation.
const validScore = value => Number.isInteger(value) && value >= 0 && value <= 100;

export function comparisonRadar(item) {
  if (!item?.assessment || !Array.isArray(item.framework?.competencies)) return null;
  const entries = item.assessment.assessment_result?.competencies;
  if (!Array.isArray(entries) || !Array.isArray(item.overrides)) return null;
  const rows = item.framework.competencies.map(competency => {
    const entry = entries.find(value => value.competency_name === competency.name);
    const override = item.overrides.find(value => value.competency_name === competency.name);
    const original = validScore(entry?.score) ? entry.score : null;
    const adjusted = override ? (validScore(override.score) ? override.score : null) : original;
    return { name: competency.name, weight: competency.weight, original, adjusted, overridden: Boolean(override) };
  });
  return { rows, originalComplete: rows.every(row => row.original !== null),
    adjustedComplete: rows.every(row => row.adjusted !== null) };
}

export function radarPoints(values, radius = 90) {
  if (!Array.isArray(values) || values.length < 3 || values.some(value => !validScore(value))) return null;
  return values.map((value, index) => {
    const angle = 2 * Math.PI * index / values.length - Math.PI / 2;
    const distance = radius * value / 100;
    return `${(120 + Math.cos(angle) * distance).toFixed(2)},${(120 + Math.sin(angle) * distance).toFixed(2)}`;
  }).join(" ");
}
