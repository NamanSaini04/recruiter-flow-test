import { request } from "./api.js";
const STAGES = ["cv", "questionnaire", "psychometric", "interview"];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const validId = x => typeof x === "string" && UUID.test(x) && !/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(x);
const keysAre = (obj, keys) => obj && typeof obj === "object" && !Array.isArray(obj) && Object.keys(obj).length === keys.length && keys.every(key => Object.hasOwn(obj, key));

function validWeights(weights) {
  if (!keysAre(weights, STAGES)) return false;
  let decimals = 0;
  for (const s of STAGES) {
    const w = weights[s];
    if (typeof w !== "string" || w.length > 260 || !/^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,256})?$/.test(w)) return false;
    decimals = Math.max(decimals, (w.split(".")[1] || "").length);
  }
  const units = STAGES.map(s => { const [i, f = ""] = weights[s].split("."); return BigInt(i + f.padEnd(decimals, "0")); });
  const scale = 10n ** BigInt(decimals);
  return units.every(n => n >= 0n && n <= 100n * scale) && units.reduce((a, b) => a + b, 0n) === 100n * scale;
}

export async function getScorePreview(clientId, jobId, token, selections, signal) {
  if (!validId(clientId) || !validId(jobId) || typeof token !== "string" || !token || !Array.isArray(selections) || selections.length < 2 || selections.length > 4) throw new Error("Invalid preview selection.");
  const seen = new Set();
  for (const c of selections) {
    if (!keysAre(c, ["kind", "id"]) || !["apply", "hunt"].includes(c.kind) || !validId(c.id) || seen.has(`${c.kind}:${c.id.toLowerCase()}`)) throw new Error("Invalid preview selection.");
    seen.add(`${c.kind}:${c.id.toLowerCase()}`);
  }
  const result = await request(`/clients/${clientId}/jobs/${jobId}/comparison/overall-preview`, { token, body: {candidates: selections}, signal });
  if (!keysAre(result, ["client_id", "job_id", "configured", "settings", "candidates"]) ||
      result.client_id.toLowerCase() !== clientId.toLowerCase() || result.job_id.toLowerCase() !== jobId.toLowerCase() ||
      typeof result.configured !== "boolean" || !Array.isArray(result.candidates) || result.candidates.length !== selections.length ||
      (result.configured ? !keysAre(result.settings, ["incarnation_id", "revision", "weights"]) || !validId(result.settings.incarnation_id) || !Number.isInteger(result.settings.revision) || result.settings.revision < 1 || result.settings.revision > 2147483647 || !validWeights(result.settings.weights) : result.settings !== null)) throw new Error("Invalid score preview.");
  for (const [i, c] of result.candidates.entries()) {
    if (!keysAre(c, ["kind", "id", "overall_score", "stages"]) || c.kind !== selections[i].kind || typeof c.id !== "string" || c.id.toLowerCase() !== selections[i].id.toLowerCase() || c.overall_score !== null || !Array.isArray(c.stages) || c.stages.length !== STAGES.length || c.stages.some((stage, j) => !keysAre(stage, ["stage", "availability", "score"]) || stage.stage !== STAGES[j] || stage.availability !== "unavailable" || stage.score !== null)) throw new Error("Invalid score preview.");
  }
  return result;
}
