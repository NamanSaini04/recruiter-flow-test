import { comparisonRadar } from "./radarModel.js";

// A shared axis requires the same captured name, definition and weight. Order
// is immaterial; no mapping, normalization, or inference is performed.
function capturedFramework(item) {
  const entries = item?.framework?.competencies;
  if (!Array.isArray(entries) || entries.length < 3 || entries.length > 10) return null;
  const names = new Set();
  for (const entry of entries) {
    if (!entry || typeof entry.name !== "string" || !entry.name ||
        typeof entry.description !== "string" || !entry.description ||
        !Number.isInteger(entry.weight) || entry.weight < 1 || entry.weight > 100 || names.has(entry.name)) return null;
    names.add(entry.name);
  }
  return entries;
}

export function comparisonOverlay(items, mode) {
  if (!Array.isArray(items) || items.length < 2 || items.length > 4 || !["original", "effective"].includes(mode)) return { reason: "selection" };
  const assessed = items.map((item, index) => ({ item, index, model: comparisonRadar(item) })).filter(entry => entry.model);
  if (assessed.length < 2) return { reason: "assessments" };
  const axis = capturedFramework(assessed[0].item);
  if (!axis) return { reason: "framework" };
  for (const { item } of assessed.slice(1)) {
    const other = capturedFramework(item);
    if (!other || other.length !== axis.length || axis.some(expected => {
      const actual = other.find(value => value.name === expected.name);
      return !actual || actual.description !== expected.description || actual.weight !== expected.weight;
    })) return { reason: "framework" };
  }
  const series = assessed.map(({ model, index }) => {
    const rows = axis.map(competency => model.rows.find(row => row.name === competency.name));
    const scores = rows.map(row => mode === "original" ? row.original : row.adjusted);
    return { index, rows, scores, complete: scores.every(value => value !== null) };
  });
  return { axis, series, missingAssessments: items.map((_, index) => index).filter(index => !assessed.some(entry => entry.index === index)) };
}
