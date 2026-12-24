import { request } from "./api.js";
import { validOptionalModelId } from "./assessmentProvenance.js";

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
function validateRelease(value, clientId, jobId, expectedVersion = null) {
  if (!value || value.client_id !== clientId || value.job_id !== jobId || !Number.isSafeInteger(value.version) || value.version < 1 || (expectedVersion !== null && value.version !== expectedVersion) || !id(value.release_id) || !id(value.released_by) || typeof value.released_at !== "string" || !Number.isFinite(Date.parse(value.released_at)) || !revision(value.draft_revision) || !note(value.note, 2000) || !Array.isArray(value.items) || value.items.length > 25) throw new Error("Invalid released shortlist.");
  const seen = new Set();
  for (const item of value.items) {
    if (!item || !["apply", "hunt"].includes(item.kind) || !id(item.id) || !note(item.note, 1000) || typeof item.label !== "string" || !item.label.trim() || Array.from(item.label).length > 1000) throw new Error("Invalid released candidate.");
    const key = `${item.kind}:${item.id.toLowerCase()}`;
    if (seen.has(key)) throw new Error("Duplicate released candidate.");
    seen.add(key);
    if (item.assessment === null) continue;
    const a = item.assessment, competencies = a?.assessment_result?.competencies, framework = a?.framework?.competencies;
    if (!a || !validOptionalModelId(a.model_id) || !id(a.assessment_id) || !revision(a.competency_revision) || !nullableScore(a.overall_score) || !score(a.coverage) || !nullableScore(a.adjusted_overall_score) || !score(a.adjusted_coverage) || !Array.isArray(a.overrides) || !Array.isArray(competencies) || !Array.isArray(framework) || competencies.length !== framework.length || competencies.length > 10) throw new Error("Invalid captured assessment.");
    const names = new Set();
    for (const c of competencies) {
      const f = framework.find(entry => entry.name === c?.competency_name);
      if (!f || names.has(c.competency_name) || !score(f.weight) || typeof f.description !== "string" || !nullableScore(c.score) || (c.score !== null && !Number.isInteger(c.score)) || typeof c.rationale !== "string" || !c.rationale.trim() || !Array.isArray(c.evidence) || !Array.isArray(c.missing_evidence) || !c.missing_evidence.every(x => typeof x === "string" && x.trim()) || !c.evidence.every(e => e && (item.kind === "hunt" ? e.source === "recruiter_submitted_unverified" && e.question_id === null : e.source === "cv" ? e.question_id === null : e.source === "screening" && Number.isInteger(e.question_id) && e.question_id > 0) && typeof e.quote === "string" && e.quote.trim()) || (c.score !== null && !c.evidence.length) || (c.score === null && !c.missing_evidence.length)) throw new Error("Invalid captured competency.");
      names.add(c.competency_name);
    }
    if (!a.overrides.every(o => o && names.has(o.competency_name) && Number.isInteger(o.score) && score(o.score) && Number.isSafeInteger(o.event_id) && o.event_id > 0) || new Set(a.overrides.map(o => o.competency_name)).size !== a.overrides.length) throw new Error("Invalid captured overrides.");
  }
  return value;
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
export async function releaseShortlist(clientId, jobId, token, expectedRevision, requestId, signal) {
  if (!revision(expectedRevision) || !id(requestId)) throw new Error("Invalid shortlist release.");
  const result = await request(path(clientId, jobId, token) + "/releases", { token, signal, body: { expected_revision: expectedRevision, request_id: requestId } });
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
