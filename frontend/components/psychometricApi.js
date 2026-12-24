import { request } from "./api.js";

const uuid = value => typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
const capability = value => typeof value === "string" && /^[A-Za-z0-9_-]{32,256}$/.test(value);
const plain = value => value && typeof value === "object" && !Array.isArray(value);
const only = (value, keys) => Object.keys(value).every(key => keys.includes(key));
const bounded = (value, max) => typeof value === "string" && value.trim().length > 0 && value.length <= max;
const scope = (clientId, jobId, token) => {
  if (!uuid(clientId) || !uuid(jobId) || !token) throw new Error("Invalid assessment scope.");
  return `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/psychometric`;
};
const validVersion = n => Number.isSafeInteger(n) && n >= 0 && n <= 2147483647;
const validTemplate = t => plain(t) && uuid(t.id) && Number.isSafeInteger(t.version) && t.version > 0 && ["leadership", "saboteur", "integrated"].includes(t.kind) && bounded(t.label, 150) && bounded(t.layer, 40) && ["fictional_demo","authorized_private"].includes(t.source_kind) && bounded(t.source_version,120) && ((t.source_kind === "fictional_demo") === (t.source_version === "fictional-demo-v1"));
const validAssignment = a => plain(a) && uuid(a.id) && ["pending", "completed", "revoked"].includes(a.status) && ["apply", "hunt"].includes(a.candidate_kind) && uuid(a.candidate_id) && uuid(a.template_id) && Number.isSafeInteger(a.template_version) && a.template_version > 0 && validVersion(a.response_version) && (a.status !== "completed" || a.response_version > 0) && validVersion(a.link_revision) && ["integrated","leadership","saboteur"].includes(a.template_kind) && ["foundation","management","executive"].includes(a.layer) && ["fictional_demo","authorized_private"].includes(a.source_kind) && bounded(a.source_version,120) && ((a.source_kind === "fictional_demo") === (a.source_version === "fictional-demo-v1"));
const validResult = (r,a) => plain(r) && r.schema_version === 1 && r.source_version === a.source_version && bounded(r.source,300) && bounded(r.layer,40) &&
  r.layer === a.layer && r.validity === (a.source_kind === "fictional_demo" ? "Fictional demonstration only; not validated; not for hiring" : "Indicative; not validated") &&
  (a.source_kind === "fictional_demo") === (r.source_version === "fictional-demo-v1") &&
  (a.template_kind === "integrated" ? plain(r.leadership) && plain(r.saboteur) :
    a.template_kind === "leadership" ? plain(r.leadership) && r.saboteur === null : r.leadership === null && plain(r.saboteur));

async function timedRequest(path, options = {}) {
  const controller = new AbortController();
  const external = options.signal;
  const abort = () => controller.abort();
  if (external?.aborted) throw new Error("Assessment request cancelled.");
  external?.addEventListener("abort", abort, {once:true});
  let timer;
  try {
    const deadline = new Promise((_, reject) => {timer=setTimeout(() => {controller.abort(); const error=new Error("Assessment request timed out."); error.code="PSYCHOMETRIC_TIMEOUT"; reject(error);},15000);});
    return await Promise.race([request(path,{...options,signal:controller.signal}),deadline]);
  } finally {clearTimeout(timer);external?.removeEventListener("abort",abort);}
}

export async function listPsychometricTemplates(clientId, jobId, token, signal) {
  const data = await timedRequest(scope(clientId, jobId, token) + "/templates", {token, signal});
  if (!Array.isArray(data.templates) || data.templates.length > 100 || !data.templates.every(validTemplate)) throw new Error("Invalid templates.");
  return data.templates;
}
export async function savePsychometricTemplate(clientId, jobId, token, body, signal) {
  if (!uuid(body.template_id) || !validVersion(body.expected_version) || !["leadership", "saboteur", "integrated"].includes(body.kind) || !bounded(body.label,150) || !bounded(body.layer,40)) throw new Error("Invalid template.");
  const data = await timedRequest(scope(clientId, jobId, token) + "/templates", {token, body, signal});
  if (!validTemplate(data)) throw new Error("Template could not be confirmed.");
  return data;
}
export async function listPsychometricAssignments(clientId, jobId, token, kind, candidateId, signal) {
  if (!["apply", "hunt"].includes(kind) || !uuid(candidateId)) throw new Error("Invalid candidate.");
  const data = await timedRequest(scope(clientId, jobId, token) + `/assignments?candidate_kind=${kind}&candidate_id=${encodeURIComponent(candidateId)}`, {token, signal});
  if (!Array.isArray(data.assignments) || data.assignments.length > 100 || !data.assignments.every(a => validAssignment(a) && a.candidate_kind === kind && a.candidate_id.toLowerCase() === candidateId.toLowerCase() && (a.response_version === 0 ? a.latest_result === null : validResult(a.latest_result,a)))) throw new Error("Invalid assignments.");
  return data.assignments;
}
export async function createPsychometricAssignment(clientId, jobId, token, body, signal) {
  if (!uuid(body.assignment_id) || !["apply", "hunt"].includes(body.candidate_kind) || !uuid(body.candidate_id) || !uuid(body.template_id) || !Number.isSafeInteger(body.template_version) || body.template_version < 1) throw new Error("Invalid assignment.");
  const data = await timedRequest(scope(clientId, jobId, token) + "/assignments", {token, body, signal});
  if (!validAssignment(data.assignment) || data.assignment.id !== body.assignment_id || data.assignment.candidate_kind !== body.candidate_kind || data.assignment.candidate_id !== body.candidate_id || data.assignment.template_id !== body.template_id || data.assignment.template_version !== body.template_version || !capability(data.capability)) throw new Error("Assignment could not be confirmed.");
  return data;
}
export async function psychometricHistory(clientId, jobId, token, assignmentId, signal) {
  if (!uuid(assignmentId)) throw new Error("Invalid assignment.");
  const data = await timedRequest(scope(clientId, jobId, token) + `/assignments/${encodeURIComponent(assignmentId)}/history`, {token, signal});
  if (!validAssignment(data.assignment) || data.assignment.id !== assignmentId || !Array.isArray(data.versions) || data.versions.length > 100 || !Array.isArray(data.events) || data.events.length > 300 || !Array.isArray(data.items) || (data.versions.length && !data.items.length) || (!data.versions.length && data.items.length)) throw new Error("Invalid assessment history.");
  if (!data.versions.every(v => plain(v) && Number.isSafeInteger(v.version) && v.version >= 1 && Array.isArray(v.responses) && validResult(v.result,data.assignment) && bounded(v.submitted_at,80))) throw new Error("Invalid assessment history.");
  if (data.items.length) validatePsychometricPresentation({assignment_id:assignmentId,status:"pending",response_version:0,source_kind:"fictional_demo",items:data.items});
  return data;
}
export async function rotatePsychometricCapability(clientId, jobId, token, assignmentId, expectedRevision, expectedResponseVersion, signal) {
  if (!uuid(assignmentId) || !validVersion(expectedRevision) || !validVersion(expectedResponseVersion)) throw new Error("Invalid assignment.");
  const data = await timedRequest(scope(clientId, jobId, token) + `/assignments/${encodeURIComponent(assignmentId)}/rotate`, {token, body:{expected_revision:expectedRevision,expected_response_version:expectedResponseVersion}, signal});
  if (!validAssignment(data.assignment) || data.assignment.id !== assignmentId || data.assignment.link_revision !== expectedRevision+1 || data.assignment.response_version !== expectedResponseVersion || !capability(data.capability)) throw new Error("Link rotation could not be confirmed.");
  return data;
}

export async function revokePsychometricAssignment(clientId, jobId, token, assignmentId, expectedRevision, expectedResponseVersion, signal) {
  if (!uuid(assignmentId) || !validVersion(expectedRevision) || !validVersion(expectedResponseVersion)) throw new Error("Invalid assignment.");
  const data = await timedRequest(scope(clientId, jobId, token) + `/assignments/${encodeURIComponent(assignmentId)}/revoke`, {token, body:{expected_revision:expectedRevision,expected_response_version:expectedResponseVersion}, signal});
  if (!validAssignment(data.assignment) || data.assignment.id !== assignmentId || data.assignment.status !== "revoked" || data.assignment.link_revision !== expectedRevision+1 || data.assignment.response_version !== expectedResponseVersion) throw new Error("Revocation could not be confirmed.");
  return data.assignment;
}

export function validatePsychometricPresentation(data) {
  if (!plain(data) || !only(data,["assignment_id","status","response_version","items","source_kind"]) || !uuid(data.assignment_id) || !["pending", "completed"].includes(data.status) || !validVersion(data.response_version) || !["fictional_demo","authorized_private"].includes(data.source_kind)) throw new Error("Invalid questionnaire.");
  if (data.status === "completed") {
    if (data.response_version < 1) throw new Error("Invalid completed assessment.");
    if (data.items !== undefined && (!Array.isArray(data.items) || data.items.length)) throw new Error("Invalid completed assessment.");
    return data;
  }
  if (!Array.isArray(data.items) || !data.items.length || data.items.length > 60) throw new Error("Invalid questionnaire.");
  const seen = new Set();
  for (const item of data.items) {
    if (!plain(item) || !only(item,["id","part","stem","options"]) || !bounded(item.id,80) || seen.has(item.id) || !["A","B","C"].includes(item.part) || !bounded(item.stem,3000)) throw new Error("Invalid questionnaire item.");
    seen.add(item.id);
    if (item.part === "A") {
      if (!Array.isArray(item.options) || item.options.length < 2 || item.options.length > 10) throw new Error("Invalid questionnaire options.");
      const options = new Set();
      for (const option of item.options) {
        if (!plain(option) || !only(option,["id","text"]) || !bounded(option.id,80) || options.has(option.id) || !bounded(option.text,2000)) throw new Error("Invalid questionnaire option.");
        options.add(option.id);
      }
    } else if (item.options !== undefined && (!Array.isArray(item.options) || item.options.length)) throw new Error("Invalid questionnaire item.");
  }
  return data;
}
export async function viewPsychometricCandidate(secret, signal) {
  if (!capability(secret)) throw new Error("Invalid assessment link.");
  return validatePsychometricPresentation(await timedRequest("/psychometric/candidate/view", {token:secret, body:{}, signal, referrerPolicy:"no-referrer"}));
}
export async function submitPsychometricCandidate(secret, assignmentId, requestId, expectedVersion, responses, signal) {
  if (!capability(secret) || !uuid(assignmentId) || !uuid(requestId) || !validVersion(expectedVersion) || !Array.isArray(responses) || !responses.length || responses.length > 60) throw new Error("Invalid submission.");
  const body = {request_id:requestId, expected_version:expectedVersion, responses};
  const receipt = await timedRequest("/psychometric/candidate/submit", {token:secret, body, signal, referrerPolicy:"no-referrer"});
  if (!plain(receipt) || !only(receipt,["assignment_id","status","response_version"]) || receipt.assignment_id !== assignmentId || receipt.status !== "completed" || !validVersion(receipt.response_version) || receipt.response_version !== expectedVersion + 1) throw new Error("Submission could not be confirmed.");
  return receipt;
}
