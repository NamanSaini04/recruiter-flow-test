import { request } from "./api.js";
import { validateRelease } from "./shortlistApi.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const CODE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$/i;
const id = value => typeof value === "string" && UUID.test(value);
const same = (a,b) => id(a) && id(b) && a.toLowerCase() === b.toLowerCase();
const rev = value => Number.isSafeInteger(value) && value >= 0 && value <= 2147483647;
const instant = value => typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/i.test(value) && Number.isFinite(Date.parse(value));
const plain = value => value && typeof value === "object" && !Array.isArray(value);
const exact = (value, keys) => plain(value) && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value,key));
const validNote = value => typeof value === "string" && Array.from(value).length <= 2000 && !/[\p{Cc}\p{Cf}]/u.test(value.replace(/[\n\t]/g,""));

// Additional UI guard only. Server and database gates enforce authorization.
// An operator must still verify that loopback ports do not forward elsewhere.
export function managerUiAllowed(location, enabled = process.env.NEXT_PUBLIC_MANAGER_DEV_ENABLED === "true", api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000", staged = process.env.NEXT_PUBLIC_INVITE_ONLY === "true") {
  if (!enabled || staged) return false;
  try {
    const front = new URL(location.href), backend = new URL(api);
    const local = url => url.protocol === "http:" && ["localhost","127.0.0.1"].includes(url.hostname) && Boolean(url.port) && !url.username && !url.password;
    return local(front) && local(backend) && !backend.search && !backend.hash && ["","/"].includes(backend.pathname);
  } catch { return false; }
}

function ownerPath(client, job, token) {
  if (!id(client) || !id(job) || typeof token !== "string" || !token) throw new Error("Invalid manager scope.");
  return `/clients/${encodeURIComponent(client)}/jobs/${encodeURIComponent(job)}`;
}
function managerPath(token) {
  if (typeof token !== "string" || !token) throw new Error("Sign in to continue.");
  return "/manager";
}
export function validManagerCode(code) { return typeof code === "string" && CODE.test(code); }
export function validateManagerAccess(a, expected = {}) {
  const keys = ["id","client_id","job_id","version","owner_id","manager_id","state","revision","created_at","expires_at"];
  if (!exact(a, keys) || ![a.id,a.client_id,a.job_id,a.owner_id,a.manager_id].every(id) ||
      !rev(a.version) || a.version < 1 || !rev(a.revision) || a.revision < 1 ||
      !["pending","active","revoked"].includes(a.state) || !instant(a.created_at) || !instant(a.expires_at) ||
      (expected.id && !same(a.id,expected.id)) || (expected.client && !same(a.client_id,expected.client)) ||
      (expected.job && !same(a.job_id,expected.job)) || (expected.owner && !same(a.owner_id,expected.owner)) ||
      (expected.manager && !same(a.manager_id,expected.manager)) || (expected.version && a.version !== expected.version)) {
    throw new Error("Invalid manager access response.");
  }
  return a;
}
export function validateManagerFeedback(f, expected = {}) {
  const keys = ["invitation_id","candidate_kind","candidate_id","revision","request_id","strengths","concerns","questions","actor_id","created_at"];
  if (!exact(f,keys) || !id(f.invitation_id) || !["apply","hunt"].includes(f.candidate_kind) || !id(f.candidate_id) ||
      !rev(f.revision) || f.revision < 1 || !id(f.request_id) || !id(f.actor_id) || !instant(f.created_at) ||
      ![f.strengths,f.concerns,f.questions].every(validNote) ||
      !/[\p{L}\p{N}\p{P}\p{S}]/u.test(f.strengths+f.concerns+f.questions) ||
      (expected.invitation && !same(f.invitation_id,expected.invitation)) ||
      (expected.actor && !same(f.actor_id,expected.actor)) ||
      (expected.kind && f.candidate_kind !== expected.kind) || (expected.candidate && !same(f.candidate_id,expected.candidate))) {
    throw new Error("Invalid manager feedback response.");
  }
  return f;
}
function checkedItems(data, validate, max = 1000) {
  if (!exact(data,["items"]) || !Array.isArray(data.items) || data.items.length > max) throw new Error("Invalid manager response.");
  data.items.forEach(validate);
  return data.items;
}
export function feedbackInput(data) {
  if (!plain(data) || !id(data.request_id) || !rev(data.expected_revision) || data.expected_revision >= 2147483647 ||
      !["apply","hunt"].includes(data.candidate_kind) || !id(data.candidate_id) ||
      ![data.strengths,data.concerns,data.questions].every(validNote) || !/[\p{L}\p{N}\p{P}\p{S}]/u.test(data.strengths+data.concerns+data.questions)) {
    throw new Error("Enter visible feedback in at least one field, up to 2,000 characters each.");
  }
  return {request_id:data.request_id, expected_revision:data.expected_revision, candidate_kind:data.candidate_kind,
    candidate_id:data.candidate_id, strengths:data.strengths, concerns:data.concerns, questions:data.questions};
}
export async function createManagerInvitation(client,job,owner,version,manager,invitation,token,signal) {
  if (!id(owner) || !id(manager) || !id(invitation) || !rev(version) || version < 1) throw new Error("Invalid manager invitation.");
  const data = await request(ownerPath(client,job,token)+"/manager-invitations", {token,signal,body:{invite_id:invitation,manager_id:manager,version}});
  if (!exact(data,["invitation","code"]) || !validManagerCode(data.code) || !same(data.code.split(".")[0],invitation)) throw new Error("Invitation could not be confirmed.");
  validateManagerAccess(data.invitation,{id:invitation,client,job,owner,manager,version});
  if (data.invitation.state !== "pending" || data.invitation.revision !== 1) throw new Error("Invitation could not be confirmed.");
  return data;
}
export async function listManagerInvitations(client,job,owner,version,token,signal) {
  if (!id(owner) || !rev(version) || version < 1) throw new Error("Invalid manager scope.");
  return checkedItems(await request(ownerPath(client,job,token)+`/manager-invitations?version=${version}`,{token,signal}), a => validateManagerAccess(a,{client,job,owner,version}));
}
function offboardingRecord(value) {
  if (!exact(value,["id","state","revision"]) || !id(value.id) || !["pending","active","revoked"].includes(value.state) || !rev(value.revision) || value.revision < 1) throw new Error("Invalid offboarding response.");
  return value;
}
export async function listManagerOffboarding(client,job,version,offset,token,signal) {
  if (!rev(version) || version < 1 || !Number.isSafeInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid offboarding scope.");
  const data=await request(ownerPath(client,job,token)+`/manager-offboarding?version=${version}&offset=${offset}`,{token,signal});
  if (!exact(data,["items","has_more"]) || !Array.isArray(data.items) || data.items.length>50 || typeof data.has_more!=="boolean") throw new Error("Invalid offboarding response.");
  data.items.forEach(offboardingRecord);
  if (new Set(data.items.map(row=>row.id.toLowerCase())).size!==data.items.length) throw new Error("Invalid offboarding response.");
  return data;
}
export async function revokeManagerOffboarding(client,job,row,requestId,token,signal) {
  offboardingRecord(row);
  if(row.state==="revoked" || row.revision>=2147483647 || !id(requestId)) throw new Error("Invalid offboarding request.");
  const updated=offboardingRecord(await request(ownerPath(client,job,token)+`/manager-offboarding/${encodeURIComponent(row.id)}/revoke`,{token,signal,body:{expected_revision:row.revision,request_id:requestId}}));
  if (!same(updated.id,row.id) || updated.state!=="revoked" || updated.revision!==row.revision+1) throw new Error("Revocation could not be confirmed.");
  return updated;
}
export async function revokeManagerInvitation(client,job,owner,version,access,requestId,token,signal) {
  validateManagerAccess(access,{client,job,owner,version});
  if (!id(requestId) || access.state === "revoked") throw new Error("Invalid manager revocation.");
  const data = await request(ownerPath(client,job,token)+`/manager-invitations/${encodeURIComponent(access.id)}/revoke`,{token,signal,body:{expected_revision:access.revision,request_id:requestId}});
  const updated = validateManagerAccess(data,{id:access.id,client,job,owner,manager:access.manager_id,version});
  if (updated.state !== "revoked" || updated.revision !== access.revision+1) throw new Error("Revocation could not be confirmed.");
  return updated;
}
export async function listOwnerManagerFeedback(client,job,version,token,signal) {
  if (!rev(version) || version < 1) throw new Error("Invalid manager scope.");
  return checkedItems(await request(ownerPath(client,job,token)+`/manager-feedback?version=${version}`,{token,signal}), f => validateManagerFeedback(f));
}
export async function listManagerHistory(client,job,version,token,signal) {
  if (!rev(version) || version < 1) throw new Error("Invalid manager scope.");
  const data=await request(ownerPath(client,job,token)+`/manager-history?version=${version}`,{token,signal});
  if (!exact(data,["events"]) || !Array.isArray(data.events) || data.events.length>1000 || !data.events.every(e =>
    plain(e) && Number.isSafeInteger(e.id) && e.id>0 && id(e.invitation_id) && typeof e.action === "string" && e.action.length>0 &&
    id(e.actor_id) && (e.candidate_kind === null || ["apply","hunt"].includes(e.candidate_kind)) &&
    (e.candidate_id === null || id(e.candidate_id)) && (e.revision === null || rev(e.revision)) && instant(e.created_at))) throw new Error("Invalid manager history.");
  return data.events;
}
export async function redeemManagerInvitation(code,token,signal) {
  if (!validManagerCode(code)) throw new Error("Invalid invitation code.");
  const data = await request(managerPath(token)+"/invitations/redeem",{token,signal,body:{code}});
  return validateManagerAccess(data,{id:code.split(".")[0]});
}
export async function listManagerGrants(token,signal) {
  return checkedItems(await request(managerPath(token)+"/grants",{token,signal}), a => validateManagerAccess(a));
}
export async function getManagerGrant(idValue,token,signal) {
  if (!id(idValue)) throw new Error("Invalid manager grant.");
  const data = await request(managerPath(token)+`/grants/${encodeURIComponent(idValue)}`,{token,signal});
  if (!exact(data,["access","release"])) throw new Error("Invalid manager release.");
  const access = validateManagerAccess(data.access,{id:idValue});
  if (access.state !== "active") throw new Error("Manager access is unavailable.");
  const release = validateRelease(data.release,access.client_id,access.job_id,access.version);
  if (!same(release.released_by,access.owner_id)) throw new Error("Invalid manager release owner.");
  return {access,release};
}
export async function downloadManagerRelease(access, format, token, signal) {
  validateManagerAccess(access);
  if (access.state !== "active" || !["pdf", "xlsx"].includes(format)) throw new Error("Invalid manager export.");
  return request(managerPath(token)+`/grants/${encodeURIComponent(access.id)}/export?format=${format}`,
    {token,signal,responseType:format === "pdf" ? "shortlist-pdf" : "xlsx"});
}
export async function listGrantFeedback(access,token,signal) {
  validateManagerAccess(access);
  return checkedItems(await request(managerPath(token)+`/grants/${encodeURIComponent(access.id)}/feedback`,{token,signal}), f => validateManagerFeedback(f,{invitation:access.id,actor:access.manager_id}));
}
export async function submitManagerFeedback(access,data,token,signal) {
  validateManagerAccess(access); if (access.state !== "active") throw new Error("Manager access is unavailable.");
  const body=feedbackInput(data);
  const value=await request(managerPath(token)+`/grants/${encodeURIComponent(access.id)}/feedback`,{token,signal,body});
  validateManagerFeedback(value,{invitation:access.id,actor:access.manager_id,kind:body.candidate_kind,candidate:body.candidate_id});
  if (!same(value.request_id,body.request_id) || value.revision !== body.expected_revision+1 ||
      ["strengths","concerns","questions"].some(key => value[key] !== body[key])) throw new Error("Feedback could not be confirmed.");
  return value;
}
