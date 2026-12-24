import { request, validateCompetencyFramework } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const uuid = value => typeof value === "string" && UUID.test(value) && !/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(value);
const same = (a, b) => uuid(a) && uuid(b) && a.toLowerCase() === b.toLowerCase();
const plain = value => value !== null && typeof value === "object" && !Array.isArray(value);
const exact = (value, keys) => plain(value) && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const revision = value => Number.isSafeInteger(value) && value >= 0 && value <= 2147483647;
const instant = value => typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/i.test(value) && Number.isFinite(Date.parse(value));
const kind = value => value === "apply" || value === "hunt";
const text = (value, max, required = false) => typeof value === "string" && [...value].length <= max && (!required || Boolean(value.trim())) && !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(value.replace(/[\n\t]/g, ""));

// UI guard only; the API and database independently enforce their gates.
export function interviewerUiAllowed(location, enabled = process.env.NEXT_PUBLIC_MODULE9_INTERVIEWER_DEV_ENABLED === "true", api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000", staged = process.env.NEXT_PUBLIC_INVITE_ONLY === "true") {
  if (!enabled || staged) return false;
  try {
    const local = url => url.protocol === "http:" && ["localhost", "127.0.0.1"].includes(url.hostname) && Boolean(url.port) && !url.username && !url.password;
    const frontend = new URL(location.href), backend = new URL(api);
    return local(frontend) && local(backend) && !backend.search && !backend.hash && ["", "/"].includes(backend.pathname);
  } catch { return false; }
}

async function timed(path, options = {}) {
  const abort = new AbortController(), external = options.signal;
  const onAbort = () => abort.abort();
  if (external?.aborted) throw new Error("Request cancelled.");
  external?.addEventListener("abort", onAbort, { once: true });
  let timer;
  try {
    const deadline = new Promise((_, reject) => { timer = setTimeout(() => { abort.abort(); const error = new Error("Request timed out."); error.code = "INTERVIEWER_TIMEOUT"; reject(error); }, 15000); });
    return await Promise.race([request(path, { ...options, signal: abort.signal }), deadline]);
  } finally { clearTimeout(timer); external?.removeEventListener("abort", onAbort); }
}

export function validateAssignment(value, expected = {}) {
  const keys = ["id", "client_id", "job_id", "interview_id", "grant_id", "interviewer_id", "candidate_kind", "state", "revision", "created_by", "created_at", "revoked_by", "revoked_at"];
  if (!exact(value, keys) || ![value.id, value.client_id, value.job_id, value.interview_id, value.grant_id, value.interviewer_id, value.created_by].every(uuid) ||
      !kind(value.candidate_kind) || !["active", "revoked", "scope_unavailable"].includes(value.state) || !instant(value.created_at) ||
      !((value.state === "revoked" && value.revision === 2 && uuid(value.revoked_by) && instant(value.revoked_at)) ||
        (value.state !== "revoked" && value.revision === 1 && value.revoked_by === null && value.revoked_at === null)) ||
      (expected.id && !same(value.id, expected.id)) || (expected.kind && value.candidate_kind !== expected.kind)) throw new Error("Assignment could not be confirmed.");
  return value;
}

function evaluation(value, names) {
  return exact(value, ["competency_name", "rating", "evidence", "note"]) && typeof value.competency_name === "string" && names.has(value.competency_name) &&
    Number.isInteger(value.rating) && value.rating >= 1 && value.rating <= 5 && text(value.evidence, 2000, true) && text(value.note, 2000);
}

export function validateScorecard(value, assignment, names) {
  const keys = ["assignment_id", "interview_id", "client_id", "job_id", "candidate_kind", "interviewer_id", "revision", "request_id", "actor_id", "created_at", "evaluations"];
  if (!exact(value, keys) || !same(value.assignment_id, assignment.id) || !same(value.interview_id, assignment.interview_id) ||
      !same(value.client_id, assignment.client_id) || !same(value.job_id, assignment.job_id) || value.candidate_kind !== assignment.candidate_kind ||
      !same(value.interviewer_id, assignment.interviewer_id) || !same(value.actor_id, assignment.interviewer_id) || !uuid(value.request_id) ||
      !revision(value.revision) || value.revision < 1 || !instant(value.created_at) || !Array.isArray(value.evaluations) ||
      value.evaluations.length < 1 || value.evaluations.length > 10 || !value.evaluations.every(item => evaluation(item, names)) ||
      new Set(value.evaluations.map(item => item.competency_name)).size !== value.evaluations.length) throw new Error("Scorecard could not be confirmed.");
  return value;
}

export function validateAssignedInterview(value, expected) {
  if (!exact(value, ["assignment", "interview", "scorecard"])) throw new Error("Interview could not be confirmed.");
  const assignment = validateAssignment(value.assignment, expected), interview = value.interview;
  const keys = ["id", "candidate_kind", "candidate_id", "status", "scheduled_at", "duration_minutes", "questions", "framework_revision", "framework", "framework_approved_at", "framework_approved_by"];
  if (assignment.state !== "active" || !exact(interview, keys) || !same(interview.id, assignment.interview_id) ||
      interview.candidate_kind !== assignment.candidate_kind || !uuid(interview.candidate_id) || !["scheduled", "completed"].includes(interview.status) ||
      !instant(interview.scheduled_at) || !Number.isInteger(interview.duration_minutes) || interview.duration_minutes < 1 || interview.duration_minutes > 480 ||
      !revision(interview.framework_revision) || !instant(interview.framework_approved_at) || !same(interview.framework_approved_by, assignment.created_by)) throw new Error("Interview could not be confirmed.");
  const framework = validateCompetencyFramework(interview.framework), names = new Set(framework.competencies.map(item => item.name));
  if (!Array.isArray(interview.questions) || interview.questions.length < 1 || interview.questions.length > 30 ||
      !interview.questions.every(q => exact(q, ["id", "competency_name", "question"]) && uuid(q.id) && names.has(q.competency_name) && text(q.question, 1000, true)) ||
      new Set(interview.questions.map(q => q.id.toLowerCase())).size !== interview.questions.length ||
      [...names].some(name => !interview.questions.some(q => q.competency_name === name))) throw new Error("Interview guide could not be confirmed.");
  if (value.scorecard !== null) validateScorecard(value.scorecard, assignment, names);
  return value;
}

export async function listInterviewerAssignments(token, candidateKind, offset = 0, signal) {
  if (!token || !kind(candidateKind) || !revision(offset) || offset > 1000000) throw new Error("Invalid assignment scope.");
  const data = await timed(`/module9/interviewer/assignments?candidate_kind=${candidateKind}&offset=${offset}`, { token, signal });
  if (!exact(data, ["items", "has_more"]) || !Array.isArray(data.items) || data.items.length > 25 || typeof data.has_more !== "boolean") throw new Error("Assignments could not be confirmed.");
  data.items.forEach(item => { validateAssignment(item, { kind: candidateKind }); if (item.state !== "active") throw new Error("Assignment is unavailable."); });
  if (new Set(data.items.map(item => item.id.toLowerCase())).size !== data.items.length) throw new Error("Duplicate assignment.");
  return data;
}

export async function getInterviewerAssignment(token, id, candidateKind, signal) {
  if (!token || !uuid(id) || !kind(candidateKind)) throw new Error("Invalid assignment scope.");
  return validateAssignedInterview(await timed(`/module9/interviewer/assignments/${encodeURIComponent(id)}?candidate_kind=${candidateKind}`, { token, signal }), { id, kind: candidateKind });
}

export async function listInterviewerScorecards(token, current, offset = 0, signal) {
  const { assignment, interview } = validateAssignedInterview(current, { id: current?.assignment?.id, kind: current?.assignment?.candidate_kind });
  if (!token || !revision(offset) || offset > 1000000) throw new Error("Invalid scorecard history scope.");
  const data = await timed(`/module9/interviewer/assignments/${encodeURIComponent(assignment.id)}/history?candidate_kind=${assignment.candidate_kind}&offset=${offset}`, { token, signal });
  if (!exact(data, ["items", "has_more"]) || !Array.isArray(data.items) || data.items.length > 25 || typeof data.has_more !== "boolean") throw new Error("Scorecard history could not be confirmed.");
  const names = new Set(interview.framework.competencies.map(item => item.name));
  data.items.forEach(item => validateScorecard(item, assignment, names));
  if (new Set(data.items.map(item => item.revision)).size !== data.items.length) throw new Error("Duplicate scorecard version.");
  return data;
}

export async function submitInterviewerScorecard(token, current, attempt, signal) {
  const { assignment, interview } = validateAssignedInterview(current, { id: current?.assignment?.id, kind: current?.assignment?.candidate_kind });
  const names = new Set(interview.framework.competencies.map(item => item.name));
  if (!token || !exact(attempt, ["request_id", "expected_revision", "candidate_kind", "evaluations"]) || !uuid(attempt.request_id) ||
      !revision(attempt.expected_revision) || attempt.expected_revision >= 2147483647 || attempt.candidate_kind !== assignment.candidate_kind ||
      !Array.isArray(attempt.evaluations) || attempt.evaluations.length < 1 || attempt.evaluations.length > 10 ||
      !attempt.evaluations.every(item => evaluation(item, names)) || new Set(attempt.evaluations.map(item => item.competency_name)).size !== attempt.evaluations.length) throw new Error("Enter at least one rating with supporting evidence.");
  const saved = validateScorecard(await timed(`/module9/interviewer/assignments/${encodeURIComponent(assignment.id)}/scorecards`, { token, body: attempt, signal }), assignment, names);
  if (!same(saved.request_id, attempt.request_id) || saved.revision !== attempt.expected_revision + 1 || saved.evaluations.length !== attempt.evaluations.length ||
      !saved.evaluations.every((item, index) => ["competency_name", "rating", "evidence", "note"].every(key => item[key] === attempt.evaluations[index][key]))) throw new Error("Scorecard could not be confirmed.");
  return saved;
}
