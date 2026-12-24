import { request } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const states = new Set(["pending", "processing", "completed", "failed", "cancelled"]);
const validId = value => typeof value === "string" && UUID.test(value);
function path(clientId, jobId, token) {
  if (!validId(clientId) || !validId(jobId) || !token) throw new Error("Invalid bulk assessment scope.");
  return `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/bulk-assessments`;
}
function validItem(item) {
  return item && validId(item.id) && ["hunt", "apply"].includes(item.kind) && validId(item.candidate_id) && states.has(item.state) && typeof item.started === "boolean" &&
    (item.state === "completed" ? validId(item.assessment_id) && item.assessment_id.toLowerCase() === item.id.toLowerCase() && item.started : item.assessment_id === null) &&
    (!["pending", "cancelled", "failed"].includes(item.state) || !item.started);
}
function validateJob(value, id) {
  if (!value || value.id !== id || !states.has(value.state) || !Array.isArray(value.items) || value.items.length < 1 || value.items.length > 100 ||
      !value.items.every(validItem) || new Set(value.items.map(item => item.id)).size !== value.items.length ||
      new Set(value.items.map(item => `${item.kind}:${item.candidate_id.toLowerCase()}`)).size !== value.items.length) throw new Error("Invalid bulk assessment response.");
  const statesPresent = new Set(value.items.map(item => item.state));
  const derived = ["processing", "pending", "failed", "cancelled"].find(state => statesPresent.has(state)) || "completed";
  if (value.state !== derived) throw new Error("Invalid bulk assessment progress.");
  return value;
}
export async function createBulkAssessment(clientId, jobId, token, batchId, items, signal) {
  const endpoint = path(clientId, jobId, token);
  if (!validId(batchId) || !Array.isArray(items) || items.length < 1 || items.length > 100 ||
      !items.every(item => item && ["hunt", "apply"].includes(item.kind) && validId(item.candidate_id)) ||
      new Set(items.map(item => `${item.kind}:${item.candidate_id.toLowerCase()}`)).size !== items.length) throw new Error("Invalid bulk assessment selection.");
  const body = { batch_id: batchId, items: items.map(({kind, candidate_id}) => ({kind, candidate_id})) };
  const result = validateJob(await request(endpoint, { token, body, signal }), batchId);
  if (result.items.length !== body.items.length || result.items.some((item, index) => item.kind !== body.items[index].kind || item.candidate_id !== body.items[index].candidate_id)) throw new Error("Batch selection could not be confirmed.");
  return result;
}
export async function getBulkAssessment(clientId, jobId, token, batchId, signal) {
  if (!validId(batchId)) throw new Error("Invalid batch ID.");
  return validateJob(await request(path(clientId, jobId, token) + "/" + encodeURIComponent(batchId), { token, signal }), batchId);
}
export async function cancelBulkAssessment(clientId, jobId, token, batchId, signal) {
  if (!validId(batchId)) throw new Error("Invalid batch ID.");
  return validateJob(await request(path(clientId, jobId, token) + "/" + encodeURIComponent(batchId) + "/cancel", { token, method: "POST", signal }), batchId);
}
export async function listBulkAssessments(clientId, jobId, token, offset = 0, signal) {
  if (!Number.isSafeInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid batch offset.");
  const result = await request(path(clientId, jobId, token) + `?offset=${offset}`, { token, signal });
  if (!Array.isArray(result.jobs) || result.jobs.length > 25 || typeof result.has_more !== "boolean" ||
      !result.jobs.every(item => item && validId(item.id) && states.has(item.state) && typeof item.created_at === "string" && Number.isFinite(Date.parse(item.created_at))) ||
      new Set(result.jobs.map(item => item.id)).size !== result.jobs.length) throw new Error("Invalid bulk assessment history.");
  return result;
}
export async function reconcileBulkAssessment(clientId, jobId, token, batchId, signal) {
  if (!validId(batchId)) throw new Error("Invalid batch ID.");
  const result = await request(path(clientId, jobId, token) + "/" + encodeURIComponent(batchId) + "/reconcile", { token, method: "POST", signal });
  if (result?.id === batchId && result.state === "cancelled" && Array.isArray(result.items) && result.items.length === 0) return result;
  return validateJob(result, batchId);
}
