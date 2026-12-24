import { request, validateCompetencyFramework } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const uuid = v => typeof v === "string" && UUID.test(v);
const plain = v => v !== null && typeof v === "object" && !Array.isArray(v);
const integer = v => Number.isSafeInteger(v) && v >= 0 && v <= 2147483647;
const string = (v, n, required = false) => typeof v === "string" && [...v].length <= n && (!required || Boolean(v.trim()));
const instant = v => typeof v === "string" && /(?:Z|[+-]\d\d:\d\d)$/i.test(v) && Number.isFinite(Date.parse(v));
const kind = v => v === "apply" || v === "hunt";
const sameQuestions = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((q, i) => q.id.toLowerCase() === b[i]?.id?.toLowerCase() && q.competency_name === b[i]?.competency_name && q.question === b[i]?.question);
const sameFramework = (a, b) => Array.isArray(a?.competencies) && Array.isArray(b?.competencies) && a.competencies.length === b.competencies.length && a.competencies.every((c, i) => c.name === b.competencies[i]?.name && c.description === b.competencies[i]?.description && c.weight === b.competencies[i]?.weight);
const sameAnswers = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => x.question_id.toLowerCase() === b[i]?.question_id?.toLowerCase() && x.answer === b[i]?.answer);
const sameEvaluations = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => x.competency_name === b[i]?.competency_name && x.rating === b[i]?.rating && x.evidence === b[i]?.evidence && x.note === b[i]?.note);
export const sameInterviewGuide = (a, b) => a.framework_revision === b.framework_revision && a.framework_approved_by === b.framework_approved_by && a.framework_approved_at === b.framework_approved_at && sameFramework(a.framework, b.framework) && sameQuestions(a.questions, b.questions);
const path = (clientId, jobId, token) => {
  if (!uuid(clientId) || !uuid(jobId) || typeof token !== "string" || !token) throw new Error("Invalid interview scope.");
  return `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/interviews`;
};

async function timedRequest(url, options = {}) {
  const abort = new AbortController(), external = options.signal;
  const onAbort = () => abort.abort();
  if (external?.aborted) throw new Error("Interview request cancelled.");
  external?.addEventListener("abort", onAbort, { once: true });
  let timer;
  try {
    const deadline = new Promise((_, reject) => { timer = setTimeout(() => { abort.abort(); const error = new Error("Interview request timed out."); error.code = "INTERVIEW_TIMEOUT"; reject(error); }, 15000); });
    return await Promise.race([request(url, { ...options, signal: abort.signal }), deadline]);
  } finally { clearTimeout(timer); external?.removeEventListener("abort", onAbort); }
}

export function validateInterview(record, expected = {}) {
  if (!plain(record) || !uuid(record.id) || !kind(record.candidate_kind) || !uuid(record.candidate_id) ||
      !["scheduled", "completed", "cancelled"].includes(record.status) || !integer(record.revision) || record.revision < 1 ||
      !instant(record.scheduled_at) || !Number.isInteger(record.duration_minutes) || record.duration_minutes < 1 || record.duration_minutes > 480 ||
      !string(record.interviewer_name, 150, true) || !string(record.notes, 4000) || !integer(record.framework_revision) ||
      !uuid(record.framework_approved_by) || !instant(record.framework_approved_at) ||
      !uuid(record.created_by) || !instant(record.created_at) || !uuid(record.updated_by) || !instant(record.updated_at)) throw new Error("Invalid interview record.");
  if (record.framework_approved_by.toLowerCase() !== record.created_by.toLowerCase() || record.updated_by.toLowerCase() !== record.created_by.toLowerCase() || Date.parse(record.updated_at) < Date.parse(record.created_at)) throw new Error("Invalid interview provenance.");
  if ((expected.id && record.id.toLowerCase() !== expected.id.toLowerCase()) ||
      (expected.kind && record.candidate_kind !== expected.kind) ||
      (expected.candidateId && record.candidate_id.toLowerCase() !== expected.candidateId.toLowerCase())) throw new Error("Interview scope mismatch.");
  const framework = validateCompetencyFramework(record.framework);
  const names = new Set(framework.competencies.map(c => c.name));
  if (!Array.isArray(record.questions) || record.questions.length < names.size || record.questions.length > 30 ||
      !record.questions.every(q => plain(q) && uuid(q.id) && names.has(q.competency_name) && string(q.question, 1000, true)) ||
      new Set(record.questions.map(q => q.id.toLowerCase())).size !== record.questions.length ||
      [...names].some(n => !record.questions.some(q => q.competency_name === n))) throw new Error("Invalid interview guide.");
  const questionIds = new Set(record.questions.map(q => q.id.toLowerCase()));
  if (!Array.isArray(record.answers) || record.answers.length > 30 || !record.answers.every(a => plain(a) && uuid(a.question_id) && questionIds.has(a.question_id.toLowerCase()) && string(a.answer, 2000, true)) ||
      new Set(record.answers.map(a => a.question_id.toLowerCase())).size !== record.answers.length) throw new Error("Invalid interview answers.");
  if (!Array.isArray(record.evaluations) || record.evaluations.length > 10 ||
      !record.evaluations.every(e => plain(e) && names.has(e.competency_name) && (e.rating === null || Number.isInteger(e.rating) && e.rating >= 0 && e.rating <= 100) && string(e.evidence, 2000) && string(e.note, 2000) && (e.rating === null || Boolean(e.evidence.trim()))) ||
      new Set(record.evaluations.map(e => e.competency_name)).size !== record.evaluations.length) throw new Error("Invalid interview evaluations.");
  return record;
}

export async function listInterviews(clientId, jobId, token, candidateKind, candidateId, offset = 0, signal) {
  if (!kind(candidateKind) || !uuid(candidateId) || !integer(offset) || offset > 1000000) throw new Error("Invalid interview scope.");
  const data = await timedRequest(path(clientId, jobId, token) + `?candidate_kind=${candidateKind}&candidate_id=${encodeURIComponent(candidateId)}&offset=${offset}`, { token, signal });
  if (!plain(data) || !Array.isArray(data.interviews) || data.interviews.length > 25 || typeof data.has_more !== "boolean") throw new Error("Invalid interview list.");
  const records = data.interviews.map(x => validateInterview(x, { kind: candidateKind, candidateId }));
  if (new Set(records.map(x => x.id.toLowerCase())).size !== records.length) throw new Error("Duplicate interview.");
  return { interviews: records, has_more: data.has_more };
}

export async function createInterview(clientId, jobId, token, body, signal) {
  if (!plain(body) || !uuid(body.interview_id) || !kind(body.candidate_kind) || !uuid(body.candidate_id) || !integer(body.expected_framework_revision)) throw new Error("Invalid interview request.");
  const data = await timedRequest(path(clientId, jobId, token), { token, body, signal });
  const record = validateInterview(data, { id: body.interview_id, kind: body.candidate_kind, candidateId: body.candidate_id });
  if (record.framework_revision !== body.expected_framework_revision || !sameQuestions(record.questions, body.questions)) throw new Error("Interview could not be confirmed.");
  if (record.revision === 1 && (record.status !== "scheduled" || Date.parse(record.scheduled_at) !== Date.parse(body.scheduled_at) || record.duration_minutes !== body.duration_minutes || record.interviewer_name !== body.interviewer_name || record.notes || record.answers.length || record.evaluations.length)) throw new Error("Interview could not be confirmed.");
  return record;
}

export async function getInterview(clientId, jobId, token, interviewId, expected, signal) {
  if (!uuid(interviewId)) throw new Error("Invalid interview ID.");
  return validateInterview(await timedRequest(path(clientId, jobId, token) + `/${encodeURIComponent(interviewId)}`, { token, signal }), { ...expected, id: interviewId });
}

export async function updateInterview(clientId, jobId, token, interviewId, body, expected, signal) {
  if (!uuid(interviewId) || !plain(body) || !uuid(body.request_id) || !integer(body.expected_revision) || body.expected_revision < 1) throw new Error("Invalid interview update.");
  const result = validateInterview(await timedRequest(path(clientId, jobId, token) + `/${encodeURIComponent(interviewId)}/update`, { token, body, signal }), { ...expected, id: interviewId });
  if (result.revision !== body.expected_revision + 1 || result.status !== body.status || Date.parse(result.scheduled_at) !== Date.parse(body.scheduled_at) || result.duration_minutes !== body.duration_minutes || result.interviewer_name !== body.interviewer_name || result.notes !== body.notes || !sameAnswers(result.answers, body.answers) || !sameEvaluations(result.evaluations, body.evaluations)) throw new Error("Interview update could not be confirmed.");
  return result;
}

export async function getInterviewHistory(clientId, jobId, token, interviewId, expected, offset = 0, signal) {
  if (!uuid(interviewId) || !integer(offset) || offset > 1000000) throw new Error("Invalid interview history request.");
  const data = await timedRequest(path(clientId, jobId, token) + `/${encodeURIComponent(interviewId)}/history?offset=${offset}`, { token, signal });
  if (!plain(data) || !Array.isArray(data.versions) || data.versions.length > 25 || typeof data.has_more !== "boolean") throw new Error("Invalid interview history.");
  const interview = validateInterview(data.interview, { ...expected, id: interviewId });
  for (const v of data.versions) {
    if (!plain(v) || !integer(v.revision) || v.revision < 1 || typeof v.action !== "string" || !uuid(v.actor_id) || !instant(v.created_at)) throw new Error("Invalid interview history event.");
    const record = validateInterview(v.record, { ...expected, id: interviewId });
    if (record.revision !== v.revision || !sameInterviewGuide(record, interview)) throw new Error("Interview history changed.");
  }
  return { interview, versions: data.versions, has_more: data.has_more };
}
