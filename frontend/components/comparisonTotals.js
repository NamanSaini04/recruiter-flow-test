import { comparisonRadar } from "./radarModel.js";

// This is a competency-only arithmetic mean, not the four-stage overall score.
// Never fill an unscored competency with zero or average an incomplete set.
function completeMean(values) {
  if (!values.length || values.some(value => !Number.isInteger(value) || value < 0 || value > 100)) return null;
  return Math.round(values.reduce((sum, value) => sum + value, 0) * 100 / values.length) / 100;
}

const validTotal = value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;

export function comparisonTotals(item) {
  const radar = comparisonRadar(item);
  if (!radar || !radar.rows.length) return null;
  const original = completeMean(radar.rows.map(row => row.original));
  const effective = completeMean(radar.rows.map(row => row.adjusted));
  return {
    original, effective,
    weightedOriginal: original !== null && item.assessment.coverage === 100 && validTotal(item.assessment.overall_score)
      ? item.assessment.overall_score : null,
    weightedEffective: effective !== null && item.adjusted_coverage === 100 && validTotal(item.adjusted_overall_score)
      ? item.adjusted_overall_score : null,
  };
}
