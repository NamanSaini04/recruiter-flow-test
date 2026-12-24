import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { webcrypto } from "node:crypto";
import { createBulkAssessment, getBulkAssessment, listBulkAssessments, cancelBulkAssessment, reconcileBulkAssessment } from "../components/bulkAssessmentApi.js";
import { bulkAssessmentAttemptStore } from "../components/bulkAssessmentAttempts.js";
import { assessmentProvenance, validOptionalModelId } from "../components/assessmentProvenance.js";
const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const client = id(1), job = id(2), batch = id(3), itemId = id(4), candidate = id(5), assessment = itemId, owner = id(7);
const selected = [{kind:"hunt", candidate_id:candidate}];
const pending = {id:batch, state:"pending", items:[{id:itemId, kind:"hunt", candidate_id:candidate, state:"pending", started:false, assessment_id:null}]};
const json = (data, status = 200) => new Response(JSON.stringify(data), {status});
afterEach(() => mock.restoreAll());

test("bulk create sends only explicit selection and stable ID within authenticated job scope", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(pending));
  assert.deepEqual(await createBulkAssessment(client, job, "fictional-token", batch, [{...selected[0], evidence_text:"not sent"}]), pending);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.ok(url.includes(`/clients/${client}/jobs/${job}/bulk-assessments`));
  assert.equal(options.headers.Authorization, "Bearer fictional-token");
  assert.deepEqual(JSON.parse(options.body), {batch_id:batch, items:selected});
  assert.equal(options.cache, "no-store");
  await assert.rejects(createBulkAssessment(client, job, "fictional-token", batch, [...selected, ...selected]), /selection/);
  assert.equal(fetch.mock.callCount(), 1);
});

test("job reads, cancellation and history validate state and protect scope", async () => {
  const completed = {...pending, state:"completed", items:[{...pending.items[0], state:"completed", started:true, assessment_id:assessment}]};
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("?offset=25") ? json({jobs:[{id:batch,state:"completed",created_at:"2026-12-24T10:00:00Z"}],has_more:false}) : json(completed));
  assert.equal((await getBulkAssessment(client, job, "fictional-token", batch)).items[0].assessment_id, assessment);
  assert.equal((await cancelBulkAssessment(client, job, "fictional-token", batch)).state, "completed");
  assert.equal(fetch.mock.calls[1].arguments[1].method, "POST");
  assert.equal((await listBulkAssessments(client, job, "fictional-token", 25)).jobs.length, 1);
  assert.equal((await reconcileBulkAssessment(client, job, "fictional-token", batch)).state, "completed");
  fetch.mock.mockImplementation(async () => json({id:batch,state:"cancelled",items:[]}));
  assert.deepEqual(await reconcileBulkAssessment(client, job, "fictional-token", batch), {id:batch,state:"cancelled",items:[]});
  fetch.mock.mockImplementation(async () => json({...pending, state:"completed", items:[{...pending.items[0], state:"completed", started:true, assessment_id:id(99)}]}));
  await assert.rejects(getBulkAssessment(client, job, "fictional-token", batch), /Invalid bulk assessment response/);
  fetch.mock.mockImplementation(async () => json({...pending, state:"completed"}));
  await assert.rejects(getBulkAssessment(client, job, "fictional-token", batch), /Invalid bulk assessment progress/);
  fetch.mock.mockImplementation(async () => json({...pending, items:[{...pending.items[0], state:"completed"}]}));
  await assert.rejects(getBulkAssessment(client, job, "fictional-token", batch), /Invalid bulk assessment response/);
  fetch.mock.mockImplementation(async () => json({...pending, items:[{...pending.items[0], candidate_id:id(99)}]}));
  await assert.rejects(createBulkAssessment(client, job, "fictional-token", batch, selected), /could not be confirmed/);
});

test("recovery stores only an opaque owner-scoped ID and preserves it across reload", async () => {
  const data = new Map();
  const storage = {getItem:key => data.get(key) ?? null, setItem:(key,value) => data.set(key,value), removeItem:key => data.delete(key)};
  const first = await bulkAssessmentAttemptStore({ownerId:owner,clientId:client,jobId:job},{storage,crypto:webcrypto});
  const requestId = first.reserve();
  const second = await bulkAssessmentAttemptStore({ownerId:owner,clientId:client,jobId:job},{storage,crypto:webcrypto});
  assert.equal(second.read(), requestId); assert.equal(second.reserve(), requestId);
  assert.deepEqual([...data.values()], [requestId]);
  assert.throws(() => second.clear(id(99)), /recovery/); second.clear(requestId); assert.equal(first.read(), null);
  const other = await bulkAssessmentAttemptStore({ownerId:id(8),clientId:client,jobId:job},{storage,crypto:webcrypto});
  assert.equal(other.read(), null);
});

test("mock provenance is prominent and old snapshots remain explicitly unknown", () => {
  assert.match(assessmentProvenance("fictional-mock-only"), /FICTIONAL MOCK ASSESSMENT/);
  assert.match(assessmentProvenance(undefined), /not captured/);
  assert.match(assessmentProvenance("fictional-mock-only-v2"), /Assessment model/);
  assert.equal(validOptionalModelId({}), false); assert.equal(validOptionalModelId(null), false); assert.equal(validOptionalModelId(""), false);
});
