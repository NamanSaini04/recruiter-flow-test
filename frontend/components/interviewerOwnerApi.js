import { request, validateCompetencyFramework } from "./api.js";
import { validateAssignment, validateScorecard } from "./interviewerApi.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const interviewerOwnerUuid = value => typeof value === "string" && UUID.test(value) && !/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(value);
const same = (a, b) => interviewerOwnerUuid(a) && interviewerOwnerUuid(b) && a.toLowerCase() === b.toLowerCase();
const kind = value => value === "apply" || value === "hunt";
const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const instant = value => typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/i.test(value) && Number.isFinite(Date.parse(value));
const offsetOk = value => Number.isSafeInteger(value) && value >= 0 && value <= 1000000;

export function ownerInterviewAssignable(record) {
  return Boolean(record && interviewerOwnerUuid(record.id) && kind(record.candidate_kind) && ["scheduled", "completed"].includes(record.status));
}

export function ownerInterviewScope(value) {
  if (!exact(value, ["owner_id", "client_id", "job_id", "interview_id", "candidate_kind"]) ||
      ![value.owner_id, value.client_id, value.job_id, value.interview_id].every(interviewerOwnerUuid) || !kind(value.candidate_kind)) throw new Error("Invalid interview scope.");
  return value;
}

async function timed(path, options = {}) {
  const abort = new AbortController(), external = options.signal;
  const onAbort = () => abort.abort();
  if (external?.aborted) throw new Error("Request cancelled.");
  external?.addEventListener("abort", onAbort, { once: true });
  let timer;
  try {
    const deadline = new Promise((_, reject) => { timer = setTimeout(() => { abort.abort(); const error = new Error("Request timed out."); error.code = "OWNER_INTERVIEW_TIMEOUT"; reject(error); }, 15000); });
    return await Promise.race([request(path, { ...options, signal: abort.signal }), deadline]);
  } finally { clearTimeout(timer); external?.removeEventListener("abort", onAbort); }
}

const endpoint = scope => `/module9/interviewer/clients/${encodeURIComponent(scope.client_id)}/jobs/${encodeURIComponent(scope.job_id)}/interviews/${encodeURIComponent(scope.interview_id)}`;
const scoped = (assignment, scope) => {
  validateAssignment(assignment, { kind: scope.candidate_kind });
  if (!same(assignment.client_id, scope.client_id) || !same(assignment.job_id, scope.job_id) ||
      !same(assignment.interview_id, scope.interview_id) || !same(assignment.created_by, scope.owner_id) ||
      (assignment.state === "revoked" && !same(assignment.revoked_by, scope.owner_id))) throw new Error("Assignment scope could not be confirmed.");
  return assignment;
};
const page = value => {
  if (!exact(value, ["items", "has_more"]) || !Array.isArray(value.items) || value.items.length > 25 || typeof value.has_more !== "boolean") throw new Error("Interview records could not be confirmed.");
  return value;
};

export async function listOwnerInterviewAssignments(token, scope, offset = 0, signal) {
  ownerInterviewScope(scope);
  if (!token || !offsetOk(offset)) throw new Error("Invalid interview scope.");
  const data = page(await timed(`${endpoint(scope)}/assignments?candidate_kind=${scope.candidate_kind}&offset=${offset}`, { token, signal }));
  data.items.forEach(item => scoped(item, scope));
  if (new Set(data.items.map(item => item.id.toLowerCase())).size !== data.items.length) throw new Error("Duplicate assignment.");
  return data;
}

export async function createOwnerInterviewAssignment(token, scope, body, signal) {
  ownerInterviewScope(scope);
  if (!token || !exact(body, ["id", "request_id", "grant_id", "candidate_kind"]) ||
      ![body.id, body.request_id, body.grant_id].every(interviewerOwnerUuid) || body.candidate_kind !== scope.candidate_kind) throw new Error("Invalid assignment request.");
  const saved = scoped(await timed(`${endpoint(scope)}/assignments`, { token, body, signal }), scope);
  if (!same(saved.id, body.id) || !same(saved.grant_id, body.grant_id)) throw new Error("Assignment could not be confirmed.");
  return saved;
}

export async function revokeOwnerInterviewAssignment(token, scope, assignment, requestId, signal) {
  ownerInterviewScope(scope); scoped(assignment, scope);
  if (!token || !interviewerOwnerUuid(requestId) || !["active", "scope_unavailable"].includes(assignment.state) || assignment.revision !== 1) throw new Error("Invalid revocation request.");
  const body = { client_id: scope.client_id, job_id: scope.job_id, request_id: requestId, expected_revision: 1 };
  const saved = scoped(await timed(`/module9/interviewer/assignments/${encodeURIComponent(assignment.id)}/revoke`, { token, body, signal }), scope);
  if (!same(saved.id, assignment.id) || !same(saved.grant_id, assignment.grant_id) || !same(saved.interviewer_id, assignment.interviewer_id) ||
      saved.state !== "revoked" || !same(saved.revoked_by, scope.owner_id)) throw new Error("Revocation could not be confirmed.");
  return saved;
}

export async function listOwnerInterviewScores(token, scope, framework, offset = 0, signal) {
  ownerInterviewScope(scope);
  if (!token || !offsetOk(offset)) throw new Error("Invalid interview scope.");
  const names = new Set(validateCompetencyFramework(framework).competencies.map(item => item.name));
  const data = page(await timed(`${endpoint(scope)}/scorecards?candidate_kind=${scope.candidate_kind}&offset=${offset}`, { token, signal }));
  for (const item of data.items) {
    if (!item || !interviewerOwnerUuid(item.assignment_id) || !interviewerOwnerUuid(item.interviewer_id)) throw new Error("Scorecard could not be confirmed.");
    validateScorecard(item, { id: item.assignment_id, interviewer_id: item.interviewer_id, interview_id: scope.interview_id,
      client_id: scope.client_id, job_id: scope.job_id, candidate_kind: scope.candidate_kind }, names);
  }
  if (new Set(data.items.map(item => `${item.assignment_id.toLowerCase()}:${item.revision}`)).size !== data.items.length) throw new Error("Duplicate scorecard.");
  return data;
}

export async function listOwnerInterviewEvents(token, scope, offset = 0, signal) {
  ownerInterviewScope(scope);
  if (!token || !offsetOk(offset)) throw new Error("Invalid interview scope.");
  const data = await timed(`${endpoint(scope)}/assignments/history?candidate_kind=${scope.candidate_kind}&offset=${offset}`, { token, signal });
  if (!exact(data, ["events", "has_more"]) || !Array.isArray(data.events) || data.events.length > 25 || typeof data.has_more !== "boolean") throw new Error("Interview history could not be confirmed.");
  for (const item of data.events) {
    if (!exact(item, ["id", "assignment_id", "client_id", "job_id", "interview_id", "interviewer_id", "action", "actor_id", "revision", "created_at"]) ||
        !Number.isSafeInteger(item.id) || item.id < 1 || !interviewerOwnerUuid(item.assignment_id) || !interviewerOwnerUuid(item.interviewer_id) ||
        !same(item.client_id, scope.client_id) || !same(item.job_id, scope.job_id) || !same(item.interview_id, scope.interview_id) ||
        !Number.isSafeInteger(item.revision) || item.revision < 1 || item.revision > 2147483647 || !instant(item.created_at) ||
        !["assigned", "revoked", "scope_detached", "score_submitted"].includes(item.action) ||
        (item.action === "scope_detached" ? item.actor_id !== null : !interviewerOwnerUuid(item.actor_id)) ||
        (["assigned", "revoked"].includes(item.action) && !same(item.actor_id, scope.owner_id)) ||
        (item.action === "score_submitted" && !same(item.actor_id, item.interviewer_id))) throw new Error("Interview history could not be confirmed.");
  }
  if (new Set(data.events.map(item => item.id)).size !== data.events.length) throw new Error("Duplicate event.");
  return data;
}

// The browser stores only an opaque assignment UUID under a scope-derived hash.
// It never persists the bearer token, recruiter-entered grant, evidence or a
// candidate identifier. Unavailable storage blocks issuance, not metadata reads.
export async function interviewerRecoveryKey(scope, cryptoApi = globalThis.crypto) {
  ownerInterviewScope(scope);
  if (!cryptoApi?.subtle?.digest) throw new Error("Safe recovery storage is unavailable.");
  const source = [scope.owner_id, scope.client_id, scope.job_id, scope.interview_id].map(value => value.toLowerCase()).concat(scope.candidate_kind).join(":");
  const hash = await cryptoApi.subtle.digest("SHA-256", new TextEncoder().encode(source));
  return "m9-interview-pending:" + Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
}

export function readInterviewerRecovery(storage, key) {
  const value = storage.getItem(key);
  if (value !== null && !interviewerOwnerUuid(value)) throw new Error("Recovery metadata is invalid.");
  return value;
}

export function rememberInterviewerRecovery(storage, key, id) {
  if (!interviewerOwnerUuid(id)) throw new Error("Invalid recovery identifier.");
  if (storage.getItem(key) !== null) throw new Error("An assignment is already unconfirmed.");
  storage.setItem(key, id);
  if (storage.getItem(key) !== id) throw new Error("Safe recovery storage is unavailable.");
}

export function clearInterviewerRecovery(storage, key, id) {
  if (!interviewerOwnerUuid(id) || storage.getItem(key) !== id) throw new Error("Recovery metadata changed.");
  storage.removeItem(key);
  if (storage.getItem(key) !== null) throw new Error("Recovery metadata could not be cleared.");
}
