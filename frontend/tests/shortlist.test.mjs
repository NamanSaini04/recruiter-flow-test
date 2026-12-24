import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { webcrypto } from "node:crypto";
import { getShortlistDraft, getShortlistCapabilities, saveShortlistDraft, reviewShortlist, sameReviewedItems, releaseShortlist, releaseLegacyShortlist, reconcileShortlistRelease, getShortlistRelease, listShortlistReleases, getShortlistHistory, downloadShortlistRelease } from "../components/shortlistApi.js";
import { shortlistAttemptStore } from "../components/shortlistAttempts.js";

const client = "10000000-0000-4000-8000-000000000001", job = "10000000-0000-4000-8000-000000000002", owner = "10000000-0000-4000-8000-000000000003", app = "10000000-0000-4000-8000-000000000004", hunt = "10000000-0000-4000-8000-000000000005", releaseId = "10000000-0000-4000-8000-000000000006", assessmentId = "10000000-0000-4000-8000-000000000007";
const draft = { revision: 1, note: "Fictional shortlist note", items: [{ kind: "apply", id: app, label: "Fictional Applicant", note: "Fictional note" }, { kind: "hunt", id: hunt, label: "Unverified title", note: "" }] };
const assessment = { assessment_id: assessmentId, competency_revision: 1, framework: { competencies: [{ name: "Python", description: "Programming", weight: 100 }] }, assessment_result: { competencies: [{ competency_name: "Python", score: 50, rationale: "Fictional example", evidence: [{ source: "cv", question_id: null, quote: "Built a fictional service" }], missing_evidence: [] }] }, overall_score: 50, coverage: 100, overrides: [{ competency_name: "Python", score: 70, event_id: 1 }], adjusted_overall_score: 70, adjusted_coverage: 100 };
const release = { client_id: client, job_id: job, version: 1, release_id: releaseId, released_by: owner, released_at: "2026-12-23T10:00:00Z", draft_revision: 1, note: draft.note, items: [{ ...draft.items[0], assessment }, { ...draft.items[1], assessment: null }] };
const fingerprint = [{ candidate_id: app, assessment_id: assessmentId, interview_versions: [] }];
const preview = { revision: 1, fingerprint, items: structuredClone(release.items) };
const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json" } });
afterEach(() => mock.restoreAll());

test("draft saves send IDs and notes only, authenticated and scoped", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(draft));
  assert.deepEqual(await getShortlistDraft(client, job, "fictional-token"), draft);
  await saveShortlistDraft(client, job, "fictional-token", { ...draft, items: draft.items.map(x => ({ ...x, injected_score: 99 })) });
  const [url, options] = fetch.mock.calls[1].arguments;
  assert.ok(url.includes(`/clients/${client}/jobs/${job}/shortlist/draft`)); assert.equal(options.headers.Authorization, "Bearer fictional-token"); assert.equal(options.cache, "no-store"); assert.equal(options.method, "PUT");
  assert.deepEqual(JSON.parse(options.body), { expected_revision: 1, note: draft.note, items: draft.items.map(({ kind, id, note }) => ({ kind, id, note })) }); assert.ok(!url.includes("fictional-token"));
});

test("release, retrieval and recovery preserve frozen assessment and explicit missing data", async () => {
  const fetch = mock.method(globalThis, "fetch", async (url, options) => url.endsWith("/reconcile") ? json({ state: "completed", revision: 2, release }) : options.method === "POST" ? json({ revision: 2, release }) : json(release));
  const saved = await releaseShortlist(client, job, "fictional-token", 1, releaseId, fingerprint);
  assert.equal(saved.release.items[0].assessment.overall_score, 50); assert.equal(saved.release.items[0].assessment.adjusted_overall_score, 70);
  assert.equal(saved.release.items[0].assessment.assessment_result.competencies[0].evidence[0].quote, "Built a fictional service"); assert.equal(saved.release.items[1].assessment, null);
  assert.equal((await getShortlistRelease(client, job, "fictional-token", 1)).release_id, releaseId);
  assert.equal((await reconcileShortlistRelease(client, job, "fictional-token", 1, releaseId)).state, "completed");
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), { expected_revision: 1, request_id: releaseId, fingerprint });
  fetch.mock.mockImplementation(async () => json({ state: "cancelled" })); assert.equal((await reconcileShortlistRelease(client, job, "fictional-token", 1, releaseId)).state, "cancelled");
});

test("legacy release requires an explicit server capability and is never inferred from failure", async () => {
  const fetch=mock.method(globalThis,"fetch",async()=>json({review_mode:"legacy"}));
  assert.equal(await getShortlistCapabilities(client,job,"fictional-token"),"legacy");
  assert.ok(fetch.mock.calls[0].arguments[0].endsWith("/shortlist/capabilities"));
  for (const mode of ["enhanced","unavailable"]) {fetch.mock.mockImplementation(async()=>json({review_mode:mode})); assert.equal(await getShortlistCapabilities(client,job,"fictional-token"),mode);}
  for (const value of [{review_mode:"unknown"},{review_mode:"legacy",extra:true},{}]) {fetch.mock.mockImplementation(async()=>json(value)); await assert.rejects(getShortlistCapabilities(client,job,"fictional-token"));}
  for (const status of [401,403,404,503]) {fetch.mock.mockImplementation(async()=>json({detail:"Denied"},status)); await assert.rejects(getShortlistCapabilities(client,job,"fictional-token"),error=>error.status===status);}
  fetch.mock.mockImplementation(async()=>json({revision:2,release}));
  assert.equal((await releaseLegacyShortlist(client,job,"fictional-token",1,releaseId)).release.release_id,releaseId);
  assert.ok(fetch.mock.calls.at(-1).arguments[0].endsWith("/releases"));
  assert.deepEqual(JSON.parse(fetch.mock.calls.at(-1).arguments[1].body),{expected_revision:1,request_id:releaseId});
  const wrong=structuredClone(release); wrong.items[0].interviews=[];
  fetch.mock.mockImplementation(async()=>json({revision:2,release:wrong}));
  await assert.rejects(releaseLegacyShortlist(client,job,"fictional-token",1,releaseId),/legacy/);
});

test("review requires the exact saved candidates and uses the server fingerprint unchanged", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(preview));
  const result = await reviewShortlist(client, job, "fictional-token", draft, owner);
  assert.deepEqual(result, preview);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.ok(url.endsWith(`/clients/${client}/jobs/${job}/shortlist/review`));
  assert.deepEqual(JSON.parse(options.body), { expected_revision: 1 });
  fetch.mock.mockImplementation(async () => json({ revision: 2, release }));
  await releaseShortlist(client, job, "fictional-token", 1, releaseId, result.fingerprint);
  assert.ok(fetch.mock.calls[1].arguments[0].endsWith("/releases/reviewed"));
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body), { expected_revision: 1, request_id: releaseId, fingerprint });
  for (const bad of [
    {...preview, revision: 2}, {...preview, fingerprint: null}, {...preview, items: [...preview.items].reverse()},
    {...preview, items: preview.items.map((x,i) => i ? x : {...x, note: "Changed"})},
    {...preview, items: preview.items.map((x,i) => i ? x : {...x, id: owner})},
  ]) { fetch.mock.mockImplementation(async () => json(bad)); await assert.rejects(reviewShortlist(client, job, "fictional-token", draft, owner)); }
  assert.equal(sameReviewedItems(preview.items, structuredClone(preview.items)), true);
  const changed = structuredClone(preview.items); changed[0].assessment.overall_score = 51;
  assert.equal(sameReviewedItems(preview.items, changed), false);
});

test("frozen score overrides preserve complete attribution or explicitly absent legacy data", async () => {
  const captured=structuredClone(release);
  Object.assign(captured.items[0].assessment.overrides[0],{reason:"Fictional reviewer reason",actor_id:owner,created_at:"2026-12-23T10:00:00Z"});
  const fetch=mock.method(globalThis,"fetch",async()=>json(captured));
  assert.equal((await getShortlistRelease(client,job,"fictional-token",1)).items[0].assessment.overrides[0].reason,"Fictional reviewer reason");
  for (const change of [x=>delete x.actor_id,x=>{x.reason="";},x=>{x.actor_id="bad";},x=>{x.created_at="invalid";}]) {
    const bad=structuredClone(captured);change(bad.items[0].assessment.overrides[0]);fetch.mock.mockImplementation(async()=>json(bad));
    await assert.rejects(getShortlistRelease(client,job,"fictional-token",1),/captured overrides/);
  }
  fetch.mock.mockImplementation(async()=>json(release));
  assert.equal(Object.hasOwn((await getShortlistRelease(client,job,"fictional-token",1)).items[0].assessment.overrides[0],"reason"),false);
});

test("captured interview and psychometric evidence are checked even without AI assessment", async () => {
  const interview = {id: releaseId, candidate_kind:"hunt", candidate_id:hunt, status:"completed", revision:2, scheduled_at:"2026-12-29T10:00:00Z", duration_minutes:60, interviewer_name:"Fictional interviewer", notes:"Fictional notes", questions:[{id:assessmentId,competency_name:"Python",question:"Describe a fictional project."}], answers:[], evaluations:[{competency_name:"Python",rating:70,evidence:"Fictional interview evidence",note:"Fictional note"}], framework_revision:1, framework:assessment.framework, framework_approved_by:owner, framework_approved_at:"2026-12-23T10:00:00Z", created_by:owner, created_at:"2026-12-23T10:00:00Z", updated_by:owner, updated_at:"2026-12-23T10:00:00Z"};
  const result = {schema_version:1,source:"Fictional source",source_version:"fictional-demo-v1",layer:"foundation",validity:"Fictional demonstration only; not validated; not for hiring",leadership:{raw_score:30,core_index:66.67,comparison_index:6.67,band:"Solid",dimensions:Array.from({length:10},(_,i)=>({item_id:`fictional-${i}`,dimension:`Fictional dimension ${i}`,score:3}))},saboteur:null};
  const psych = {assignment_id:app,candidate_kind:"hunt",candidate_id:hunt,template_id:job,template_version:1,template_kind:"leadership",layer:"foundation",source_version:"fictional-demo-v1",source_kind:"fictional_demo",response_version:1,link_revision:0,status:"completed",submitted_at:"2026-12-23T10:00:00Z",result,validation_version:1};
  const captured = structuredClone(release); captured.items[1].interviews=[interview]; captured.items[1].psychometric=[psych];
  const fetch=mock.method(globalThis,"fetch",async()=>json(captured));
  assert.equal((await getShortlistRelease(client,job,"fictional-token",1)).items[1].psychometric[0].response_version,1);
  for (const mutate of [x=>{x.items[1].interviews[0].candidate_id=app;},x=>{x.items[1].interviews[0].created_by=app;},x=>{x.items[1].psychometric[0].candidate_id=app;},x=>{x.items[1].psychometric[0].responses=["private"];},x=>{x.items[1].psychometric[0].result.validity="Validated";},x=>{x.items[1].psychometric=null;}]) {
    const bad=structuredClone(captured); mutate(bad); fetch.mock.mockImplementation(async()=>json(bad));
    await assert.rejects(getShortlistRelease(client,job,"fictional-token",1));
  }
  const noCapture=structuredClone(release); fetch.mock.mockImplementation(async()=>json(noCapture));
  assert.equal(Object.hasOwn((await getShortlistRelease(client,job,"fictional-token",1)).items[1],"interviews"),false);
});

test("rejects foreign scope, malformed snapshots, invalid evidence and excess candidates", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ ...release, client_id: owner }));
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid released shortlist/);
  const bad = structuredClone(release); bad.items[0].assessment.assessment_result.competencies[0].evidence[0].source = "search_snippet";
  fetch.mock.mockImplementation(async () => json(bad)); await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid captured competency/);
  bad.items[0].assessment.assessment_result.competencies[0].evidence[0] = { source: "cv", question_id: 1, quote: "Fictional quote" };
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid captured competency/);
  bad.items[0].assessment.assessment_result.competencies[0].evidence[0] = { source: "screening", question_id: null, quote: "Fictional quote" };
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid captured competency/);
  bad.items[0].kind = "hunt"; bad.items[0].assessment.assessment_result.competencies[0].evidence[0] = { source: "recruiter_submitted_unverified", question_id: 1, quote: "Fictional quote" };
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid captured competency/);
  bad.items[0].assessment.assessment_result.competencies[0] = { competency_name: "Python", score: null, rationale: "No evidence", evidence: [], missing_evidence: [] };
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 1), /Invalid captured competency/);
  await assert.rejects(getShortlistRelease(client, job, "fictional-token", 0)); await assert.rejects(saveShortlistDraft(client, job, "fictional-token", { ...draft, items: Array(26).fill(draft.items[0]) }));
});

test("selected release version controls both authenticated, no-store exports", async () => {
  const fetch = mock.method(globalThis, "fetch", async url => url.includes("?offset=") ? json({ releases: [{ version: 1, release_id: releaseId, released_by: owner, released_at: release.released_at, draft_revision: 1 }], has_more: false }) : new Response("fictional export", { headers: { "content-type": url.includes("format=xlsx") ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "application/pdf" } }));
  assert.equal((await listShortlistReleases(client, job, "fictional-token")).releases[0].version, 1);
  for (const format of ["pdf", "xlsx"]) {
    const blob = await downloadShortlistRelease(client, job, "fictional-token", 1, format); assert.equal(await blob.text(), "fictional export");
    const [url, options] = fetch.mock.calls.at(-1).arguments; assert.ok(url.endsWith(`/releases/1/export?format=${format}`)); assert.ok(!url.includes("fictional-token")); assert.equal(options.headers.Authorization, "Bearer fictional-token"); assert.equal(options.cache, "no-store");
  }
  fetch.mock.mockImplementation(async () => new Response("bad", { headers: { "content-type": "text/html" } })); await assert.rejects(downloadShortlistRelease(client, job, "fictional-token", 1, "xlsx"), /Invalid shortlist export response/);
});

test("audit details are validated and authorization errors propagate", async () => {
  const event = { id: 1, action: "draft_saved", actor_id: owner, created_at: release.released_at, revision: 1, version: null, details: { added: [{ kind: "apply", id: app }], removed: [], item_notes_changed: [], shortlist_note_changed: true } };
  const fetch = mock.method(globalThis, "fetch", async () => json({ events: [event], has_more: false })); assert.deepEqual((await getShortlistHistory(client, job, "fictional-token")).events[0], event);
  for (const status of [401, 403, 404, 503]) { fetch.mock.mockImplementation(async () => json({ detail: "Denied" }, status)); await assert.rejects(getShortlistDraft(client, job, "fictional-token"), error => error.status === status); }
});

function memoryStorage() { const map = new Map(); return { getItem: key => map.has(key) ? map.get(key) : null, setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key), values: () => [...map.values()] }; }
test("release recovery stores only an opaque request ID and revision, scoped to owner and job", async () => {
  const storage = memoryStorage(), options = { storage, crypto: webcrypto };
  const store = await shortlistAttemptStore({ ownerId: owner, clientId: client, jobId: job }, options); const first = store.reserve(1);
  assert.equal(first.revision, 1); assert.deepEqual(store.read(), first); assert.deepEqual(store.reserve(9), first);
  assert.equal(storage.values().length, 1); assert.ok(!JSON.stringify(storage.values()).includes("Fictional")); assert.ok(!JSON.stringify(storage.values()).includes("fictional-token"));
  const other = await shortlistAttemptStore({ ownerId: app, clientId: client, jobId: job }, options); assert.equal(other.read(), null); assert.throws(() => store.clear({ ...first, revision: 2 })); store.clear(first); assert.equal(store.read(), null);
});

test("rejects tampered release receipts before recovery may be cleared", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ revision: 2, release: { ...release, release_id: app } }));
  await assert.rejects(releaseShortlist(client, job, "fictional-token", 1, releaseId, fingerprint), /could not be confirmed/);
  fetch.mock.mockImplementation(async () => json({ state: "completed", revision: 2, release: { ...release, draft_revision: 2 } }));
  await assert.rejects(reconcileShortlistRelease(client, job, "fictional-token", 1, releaseId), /could not be confirmed/);
  fetch.mock.mockImplementation(async () => json({ state: "completed", revision: 3, release }));
  await assert.rejects(reconcileShortlistRelease(client, job, "fictional-token", 1, releaseId), /could not be confirmed/);
});

test("counts Unicode code points rather than UTF-16 units for saved notes", async () => {
  const unicodeDraft = { ...draft, note: "😀".repeat(2000), items: [{ ...draft.items[0], note: "😀".repeat(1000), label: "😀".repeat(1000) }] };
  mock.method(globalThis, "fetch", async () => json(unicodeDraft));
  assert.equal((await getShortlistDraft(client, job, "fictional-token")).note, unicodeDraft.note);
  await saveShortlistDraft(client, job, "fictional-token", unicodeDraft);
});

test("shortlist export caps declared and streamed sizes, cancelling oversized or invalid responses", async () => {
  let cancelled = false;
  function stream() { return new ReadableStream({ pull(controller) { controller.enqueue(new Uint8Array(1024 * 1024)); }, cancel() { cancelled = true; } }); }
  const fetch = mock.method(globalThis, "fetch", async () => new Response(stream(), { headers: { "content-type": "application/pdf", "content-length": "5242881" } }));
  await assert.rejects(downloadShortlistRelease(client, job, "fictional-token", 1, "pdf"), /Invalid shortlist export size/); assert.equal(cancelled, true);
  cancelled = false;
  fetch.mock.mockImplementation(async () => new Response(stream(), { headers: { "content-type": "application/pdf", "content-length": "1" } }));
  await assert.rejects(downloadShortlistRelease(client, job, "fictional-token", 1, "pdf"), /Invalid shortlist export size/); assert.equal(cancelled, true);
  cancelled = false;
  fetch.mock.mockImplementation(async () => new Response(stream(), { headers: { "content-type": "application/pdf" } }));
  await assert.rejects(downloadShortlistRelease(client, job, "fictional-token", 1, "pdf"), /Invalid shortlist export size/); assert.equal(cancelled, true);
  cancelled = false;
  fetch.mock.mockImplementation(async () => new Response(stream(), { headers: { "content-type": "text/html" } }));
  await assert.rejects(downloadShortlistRelease(client, job, "fictional-token", 1, "pdf"), /Invalid shortlist export response/); assert.equal(cancelled, true);
});
