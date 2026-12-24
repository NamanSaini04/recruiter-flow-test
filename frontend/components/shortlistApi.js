import { request } from "./api.js";
import { validOptionalModelId } from "./assessmentProvenance.js";
import { validateInterview } from "./interviewApi.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const id = value => typeof value === "string" && UUID.test(value);
const revision = value => Number.isSafeInteger(value) && value >= 0 && value <= 2147483647;
const note = (value, max) => typeof value === "string" && Array.from(value).length <= max && !/[\p{Cc}\p{Cf}]/u.test(value.replace(/[\n\t]/g, ""));
const score = value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;
const nullableScore = value => value === null || score(value);
function path(clientId, jobId, token) {
  if (!id(clientId) || !id(jobId) || typeof token !== "string" || !token) throw new Error("Invalid shortlist scope.");
  return `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/shortlist`;
}
function validateDraft(value) {
  if (!value || !revision(value.revision) || !note(value.note, 2000) || !Array.isArray(value.items) || value.items.length > 25) throw new Error("Invalid shortlist draft.");
  const seen = new Set();
  for (const item of value.items) {
    if (!item || !["apply", "hunt"].includes(item.kind) || !id(item.id) || !note(item.note, 1000) || typeof item.label !== "string" || !item.label.trim() || Array.from(item.label).length > 1000) throw new Error("Invalid shortlist candidate.");
    const key = `${item.kind}:${item.id.toLowerCase()}`;
    if (seen.has(key)) throw new Error("Duplicate shortlist candidate.");
    seen.add(key);
  }
  return value;
}
const only = (value, keys) => value && typeof value === "object" && !Array.isArray(value) && Object.keys(value).every(key => keys.includes(key));
const visible = (value, max) => typeof value === "string" && value.trim().length > 0 && Array.from(value).length <= max;
const instant = value => typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/i.test(value) && Number.isFinite(Date.parse(value));

function validateCapturedPsychometric(a, candidate) {
  const keys = ["assignment_id", "candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer", "source_version", "source_kind", "response_version", "link_revision", "status", "submitted_at", "result", "validation_version"];
  const r = a?.result;
  if (!only(a, keys) || Object.keys(a).length !== keys.length || !id(a.assignment_id) || a.candidate_kind !== candidate.kind || !id(a.candidate_id) || a.candidate_id.toLowerCase() !== candidate.id.toLowerCase() || !id(a.template_id) || !revision(a.template_version) || a.template_version < 1 || !["leadership", "saboteur", "integrated"].includes(a.template_kind) || !["foundation", "management", "executive"].includes(a.layer) || !["fictional_demo", "authorized_private"].includes(a.source_kind) || !visible(a.source_version, 100) || !revision(a.response_version) || a.response_version < 1 || !Number.isSafeInteger(a.link_revision) || a.link_revision < 0 || a.status !== "completed" || !instant(a.submitted_at) || a.validation_version !== 1 || !only(r, ["schema_version", "source", "source_version", "layer", "validity", "leadership", "saboteur"]) || r.schema_version !== 1 || !visible(r.source, 200) || r.source_version !== a.source_version || r.layer !== a.layer || r.validity !== (a.source_kind === "fictional_demo" ? "Fictional demonstration only; not validated; not for hiring" : "Indicative; not validated") || ((a.source_kind === "fictional_demo") !== (a.source_version === "fictional-demo-v1"))) throw new Error("Invalid captured psychometric result.");
  const l = r.leadership, b = r.saboteur;
  if ((a.template_kind === "integrated" && (!l || !b)) || (a.template_kind === "leadership" && (!l || b !== null)) || (a.template_kind === "saboteur" && (l !== null || !b))) throw new Error("Invalid captured psychometric result.");
  if (l && (!only(l, ["raw_score", "core_index", "comparison_index", "band", "dimensions"]) || !Number.isInteger(l.raw_score) || l.raw_score < 10 || l.raw_score > 40 || !score(l.core_index) || typeof l.comparison_index !== "number" || !Number.isFinite(l.comparison_index) || l.comparison_index < 0 || l.comparison_index > 10 || !["Strong", "Solid", "Developing", "Concern"].includes(l.band) || !Array.isArray(l.dimensions) || l.dimensions.length !== 10 || !l.dimensions.every(d => only(d, ["item_id", "dimension", "score"]) && visible(d.item_id, 100) && visible(d.dimension, 120) && Number.isInteger(d.score) && d.score >= 1 && d.score <= 4))) throw new Error("Invalid captured psychometric result.");
  const band = x => ["Low", "Mild", "Moderate", "Strong"].includes(x);
  if (b && (!only(b, ["judge", "patterns", "top_patterns", "ties_unresolved", "no_dominant_pattern", "confidence"]) || !only(b.judge, ["rating", "band"]) || !Number.isInteger(b.judge.rating) || b.judge.rating < 1 || b.judge.rating > 5 || !band(b.judge.band) || !Array.isArray(b.patterns) || b.patterns.length !== 10 || !b.patterns.every(p => only(p, ["pattern", "rating", "band"]) && visible(p.pattern, 120) && Number.isInteger(p.rating) && p.rating >= 1 && p.rating <= 5 && band(p.band)) || !Array.isArray(b.top_patterns) || b.top_patterns.length > 2 || !b.top_patterns.every(p => visible(p, 120)) || typeof b.ties_unresolved !== "boolean" || typeof b.no_dominant_pattern !== "boolean" || b.confidence !== "Indicative")) throw new Error("Invalid captured psychometric result.");
}

function validateItems(items, owner = null) {
  if (!Array.isArray(items) || items.length > 25) throw new Error("Invalid shortlist items.");
  const seen = new Set();
  for (const item of items) {
    if (!item || !["apply", "hunt"].includes(item.kind) || !id(item.id) || !note(item.note, 1000) || typeof item.label !== "string" || !item.label.trim() || Array.from(item.label).length > 1000) throw new Error("Invalid released candidate.");
    const key = `${item.kind}:${item.id.toLowerCase()}`;
    if (seen.has(key)) throw new Error("Duplicate released candidate.");
    seen.add(key);
    if (Object.hasOwn(item, "interviews")) {
      if (!Array.isArray(item.interviews) || item.interviews.length > 25) throw new Error("Invalid captured interviews.");
      const interviews = item.interviews.map(record => validateInterview(record, {kind: item.kind, candidateId: item.id}));
      if (new Set(interviews.map(record => record.id.toLowerCase())).size !== interviews.length || (owner && interviews.some(record => record.created_by.toLowerCase() !== owner.toLowerCase()))) throw new Error("Invalid captured interviews.");
    }
    if (Object.hasOwn(item, "psychometric")) {
      if (!Array.isArray(item.psychometric) || item.psychometric.length > 25) throw new Error("Invalid captured psychometric results.");
      item.psychometric.forEach(value => validateCapturedPsychometric(value, item));
      if (new Set(item.psychometric.map(value => value.assignment_id.toLowerCase())).size !== item.psychometric.length) throw new Error("Invalid captured psychometric results.");
    }
    if (item.assessment === null) continue;
    const a = item.assessment, competencies = a?.assessment_result?.competencies, framework = a?.framework?.competencies;
    if (!a || !validOptionalModelId(a.model_id) || !id(a.assessment_id) || !revision(a.competency_revision) || !nullableScore(a.overall_score) || !score(a.coverage) || !nullableScore(a.adjusted_overall_score) || !score(a.adjusted_coverage) || !Array.isArray(a.overrides) || !Array.isArray(competencies) || !Array.isArray(framework) || competencies.length !== framework.length || competencies.length > 10) throw new Error("Invalid captured assessment.");
    const names = new Set();
    for (const c of competencies) {
      const f = framework.find(entry => entry.name === c?.competency_name);
      if (!f || names.has(c.competency_name) || !score(f.weight) || typeof f.description !== "string" || !nullableScore(c.score) || (c.score !== null && !Number.isInteger(c.score)) || typeof c.rationale !== "string" || !c.rationale.trim() || !Array.isArray(c.evidence) || !Array.isArray(c.missing_evidence) || !c.missing_evidence.every(x => typeof x === "string" && x.trim()) || !c.evidence.every(e => e && (item.kind === "hunt" ? e.source === "recruiter_submitted_unverified" && e.question_id === null : e.source === "cv" ? e.question_id === null : e.source === "screening" && Number.isInteger(e.question_id) && e.question_id > 0) && typeof e.quote === "string" && e.quote.trim()) || (c.score !== null && !c.evidence.length) || (c.score === null && !c.missing_evidence.length)) throw new Error("Invalid captured competency.");
      names.add(c.competency_name);
    }
    if (!a.overrides.every(o => {
      if (!o || !names.has(o.competency_name) || !Number.isInteger(o.score) || !score(o.score) || !Number.isSafeInteger(o.event_id) || o.event_id < 1) return false;
      const fields = ["reason", "actor_id", "created_at"], count = fields.filter(field => Object.hasOwn(o,field)).length;
      return count === 0 || count === 3 && visible(o.reason,1000) && note(o.reason,1000) && id(o.actor_id) && instant(o.created_at);
    }) || new Set(a.overrides.map(o => o.competency_name)).size !== a.overrides.length) throw new Error("Invalid captured overrides.");
  }
  return items;
}
export function validateRelease(value, clientId, jobId, expectedVersion = null) {
  if (!value || value.client_id !== clientId || value.job_id !== jobId || !Number.isSafeInteger(value.version) || value.version < 1 || (expectedVersion !== null && value.version !== expectedVersion) || !id(value.release_id) || !id(value.released_by) || typeof value.released_at !== "string" || !Number.isFinite(Date.parse(value.released_at)) || !revision(value.draft_revision) || !note(value.note, 2000) || !Array.isArray(value.items) || value.items.length < 1 || value.items.length > 25) throw new Error("Invalid released shortlist.");
  validateItems(value.items, value.released_by);
  return value;
}
function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === "object") return Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])]));
  return value;
}
export function sameReviewedItems(reviewed, saved) {
  try { return JSON.stringify(canonical(reviewed)) === JSON.stringify(canonical(saved)); } catch { return false; }
}
function validFingerprint(value) {
  if (!Array.isArray(value) || value.length > 25) return false;
  try { return new TextEncoder().encode(JSON.stringify(value)).length <= 100000; } catch { return false; }
}
// Review material and fingerprint remain in memory, never browser storage.
export async function reviewShortlist(clientId, jobId, token, draft, owner, signal) {
  validateDraft(draft);
  if (!id(owner) || !draft.items.length) throw new Error("Invalid shortlist review.");
  const data = await request(path(clientId, jobId, token) + "/review", {token, signal, body:{expected_revision:draft.revision}});
  if (!data || data.revision !== draft.revision || !validFingerprint(data.fingerprint) || !Array.isArray(data.items) || data.items.length !== draft.items.length) throw new Error("Invalid shortlist review.");
  validateItems(data.items, owner);
  if (data.items.some((item, index) => {
    const expected = draft.items[index];
    return item.kind !== expected.kind || item.id.toLowerCase() !== expected.id.toLowerCase() || item.label !== expected.label || item.note !== expected.note;
  })) throw new Error("Shortlist changed during review.");
  return data;
}
// An explicit owner/session-checked capability response controls the legacy
// flow. Never infer a disabled feature from a failed or unauthorized request.
export async function getShortlistCapabilities(clientId, jobId, token, signal) {
  const data = await request(path(clientId, jobId, token) + "/capabilities", {token, signal});
  if (!only(data, ["review_mode"]) || Object.keys(data).length !== 1 || !["legacy", "enhanced", "unavailable"].includes(data.review_mode)) throw new Error("Invalid shortlist capabilities.");
  return data.review_mode;
}
export async function releaseLegacyShortlist(clientId, jobId, token, expectedRevision, requestId, signal) {
  if (!revision(expectedRevision) || !id(requestId)) throw new Error("Invalid shortlist release.");
  const result = await request(path(clientId, jobId, token) + "/releases", {token, signal, body:{expected_revision:expectedRevision, request_id:requestId}});
  if (!result || result.revision !== expectedRevision + 1) throw new Error("Invalid release response.");
  const saved = validateRelease(result.release, clientId, jobId);
  if (saved.release_id !== requestId || saved.draft_revision !== expectedRevision) throw new Error("Release request could not be confirmed.");
  if (saved.items.some(item => Object.hasOwn(item,"interviews") || Object.hasOwn(item,"psychometric"))) throw new Error("Invalid legacy release.");
  return {revision:result.revision, release:saved};
}
export async function getShortlistDraft(clientId, jobId, token, signal) {
  return validateDraft(await request(path(clientId, jobId, token) + "/draft", { token, signal }));
}
export async function saveShortlistDraft(clientId, jobId, token, draft, signal) {
  if (!draft || !revision(draft.revision) || !note(draft.note, 2000) || !Array.isArray(draft.items) || draft.items.length > 25) throw new Error("Invalid shortlist draft.");
  const items = draft.items.map(item => ({ kind: item.kind, id: item.id, note: item.note }));
  for (const item of items) if (!["apply", "hunt"].includes(item.kind) || !id(item.id) || !note(item.note, 1000)) throw new Error("Invalid shortlist candidate.");
  if (new Set(items.map(item => `${item.kind}:${item.id.toLowerCase()}`)).size !== items.length) throw new Error("Duplicate shortlist candidate.");
  return validateDraft(await request(path(clientId, jobId, token) + "/draft", { token, signal, method: "PUT", body: { expected_revision: draft.revision, note: draft.note, items } }));
}
export async function releaseShortlist(clientId, jobId, token, expectedRevision, requestId, fingerprint, signal) {
  if (!revision(expectedRevision) || !id(requestId) || !validFingerprint(fingerprint)) throw new Error("Invalid shortlist release.");
  const result = await request(path(clientId, jobId, token) + "/releases/reviewed", { token, signal, body: { expected_revision: expectedRevision, request_id: requestId, fingerprint } });
  if (!result || result.revision !== expectedRevision + 1) throw new Error("Invalid release response.");
  const saved = validateRelease(result.release, clientId, jobId);
  if (saved.release_id !== requestId || saved.draft_revision !== expectedRevision) throw new Error("Release request could not be confirmed.");
  return { revision: result.revision, release: saved };
}
export async function reconcileShortlistRelease(clientId, jobId, token, expectedRevision, requestId, signal) {
  if (!revision(expectedRevision) || !id(requestId)) throw new Error("Invalid shortlist release.");
  const result = await request(path(clientId, jobId, token) + "/releases/reconcile", { token, signal, body: { expected_revision: expectedRevision, request_id: requestId } });
  if (result?.state === "cancelled" && Object.keys(result).length === 1) return result;
  if (result?.state === "completed" && result.revision === expectedRevision + 1) {
    const saved = validateRelease(result.release, clientId, jobId);
    if (saved.release_id !== requestId || saved.draft_revision !== expectedRevision) throw new Error("Release recovery could not be confirmed.");
    return { state: result.state, revision: result.revision, release: saved };
  }
  throw new Error("Release recovery could not be confirmed.");
}
export async function listShortlistReleases(clientId, jobId, token, offset = 0, signal) {
  if (!revision(offset)) throw new Error("Invalid release offset.");
  const result = await request(path(clientId, jobId, token) + "/releases?offset=" + offset, { token, signal });
  if (!Array.isArray(result.releases) || result.releases.length > 25 || typeof result.has_more !== "boolean" || !result.releases.every(v => v && Number.isSafeInteger(v.version) && v.version > 0 && id(v.release_id) && id(v.released_by) && revision(v.draft_revision) && typeof v.released_at === "string" && Number.isFinite(Date.parse(v.released_at)))) throw new Error("Invalid shortlist releases.");
  return result;
}
export async function getShortlistRelease(clientId, jobId, token, version, signal) {
  if (!Number.isSafeInteger(version) || version < 1) throw new Error("Invalid release version.");
  return validateRelease(await request(path(clientId, jobId, token) + "/releases/" + version, { token, signal }), clientId, jobId, version);
}
export async function getShortlistHistory(clientId, jobId, token, offset = 0, signal) {
  if (!revision(offset)) throw new Error("Invalid history offset.");
  const result = await request(path(clientId, jobId, token) + "/history?offset=" + offset, { token, signal });
  const references = entries => Array.isArray(entries) && entries.length <= 25 && entries.every(x => x && ["apply", "hunt"].includes(x.kind) && id(x.id));
  if (!Array.isArray(result.events) || result.events.length > 50 || typeof result.has_more !== "boolean" || !result.events.every(event => event && Number.isSafeInteger(event.id) && event.id > 0 && id(event.actor_id) && typeof event.created_at === "string" && Number.isFinite(Date.parse(event.created_at)) && revision(event.revision) && (event.action === "released" ? Number.isSafeInteger(event.version) && event.version > 0 && event.details && typeof event.details === "object" : event.action === "release_cancelled" ? event.version === null && event.details && id(event.details.request_id) && revision(event.details.expected_revision) : event.action === "draft_saved" && event.version === null && event.details && references(event.details.added) && references(event.details.removed) && references(event.details.item_notes_changed) && typeof event.details.shortlist_note_changed === "boolean"))) throw new Error("Invalid shortlist history.");
  return result;
}
export async function downloadShortlistRelease(clientId, jobId, token, version, format, signal) {
  if (!Number.isSafeInteger(version) || version < 1 || !["pdf", "xlsx"].includes(format)) throw new Error("Invalid shortlist export.");
  return request(path(clientId, jobId, token) + `/releases/${version}/export?format=${format}`, { token, signal, responseType: format === "pdf" ? "shortlist-pdf" : "xlsx" });
}
