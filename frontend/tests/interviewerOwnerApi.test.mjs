import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { afterEach, mock, test } from "node:test";
import { clearInterviewerRecovery, createOwnerInterviewAssignment, interviewerRecoveryKey, listOwnerInterviewAssignments,
  listOwnerInterviewEvents, listOwnerInterviewScores, readInterviewerRecovery,
  rememberInterviewerRecovery, revokeOwnerInterviewAssignment, ownerInterviewAssignable } from "../components/interviewerOwnerApi.js";

const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [owner, client, job, interview, grant, interviewer, assignmentId, requestId] = Array.from({ length: 8 }, (_, i) => id(i + 1));
const scope = { owner_id: owner, client_id: client, job_id: job, interview_id: interview, candidate_kind: "apply" };
const assignment = { id: assignmentId, client_id: client, job_id: job, interview_id: interview, grant_id: grant, interviewer_id: interviewer, candidate_kind: "apply", state: "active", revision: 1, created_by: owner, created_at: "2026-12-24T10:00:00Z", revoked_by: null, revoked_at: null };
const framework = { competencies: [{ name: "Planning", description: "Fictional competency", weight: 100 }] };
const score = { assignment_id: assignmentId, interview_id: interview, client_id: client, job_id: job, candidate_kind: "apply", interviewer_id: interviewer, revision: 1, request_id: requestId, actor_id: interviewer, created_at: "2026-12-24T11:00:00Z", evaluations: [{ competency_name: "Planning", rating: 4, evidence: "Fictional evidence.", note: "" }] };
const event = { id: 1, assignment_id: assignmentId, client_id: client, job_id: job, interview_id: interview, interviewer_id: interviewer, action: "assigned", actor_id: owner, revision: 1, created_at: "2026-12-24T10:00:00Z" };
const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json" } });
afterEach(() => mock.restoreAll());

test("only a scheduled or completed interview can receive a new assignment", () => {
  assert.equal(ownerInterviewAssignable({ id: interview, candidate_kind: "apply", status: "scheduled" }), true);
  assert.equal(ownerInterviewAssignable({ id: interview, candidate_kind: "hunt", status: "completed" }), true);
  for (const record of [null, { id: interview, candidate_kind: "apply", status: "cancelled" },
    { id: interview, candidate_kind: "apply", status: "unknown" }, { id: "00000000-0000-0000-0000-000000000000", candidate_kind: "apply", status: "scheduled" }]) {
    assert.equal(ownerInterviewAssignable(record), false);
  }
});

test("owner metadata is scoped, bounded and sent without caching", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ items: [assignment], has_more: false }));
  assert.equal((await listOwnerInterviewAssignments("fictional-token", scope)).items[0].id, assignmentId);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.ok(url.includes(`/clients/${client}/jobs/${job}/interviews/${interview}/assignments?candidate_kind=apply&offset=0`));
  assert.equal(options.headers.Authorization, "Bearer fictional-token");
  assert.equal(options.cache, "no-store");
  for (const item of [{ ...assignment, job_id: id(90) }, { ...assignment, interview_id: id(91) }, { ...assignment, created_by: id(92) }, { ...assignment, candidate_kind: "hunt" }, { ...assignment, state: "revoked", revision: 2, revoked_by: id(93), revoked_at: "2026-12-24T12:00:00Z" }]) {
    fetch.mock.mockImplementation(async () => json({ items: [item], has_more: false }));
    await assert.rejects(listOwnerInterviewAssignments("fictional-token", scope));
  }
  fetch.mock.mockImplementation(async () => json({ items: [assignment, assignment], has_more: false }));
  await assert.rejects(listOwnerInterviewAssignments("fictional-token", scope));
  fetch.mock.mockImplementation(async () => json({ detail: "Unavailable" }, 403));
  await assert.rejects(listOwnerInterviewAssignments("fictional-token", scope), error => error.status === 403);
});

test("assignment and revocation confirm exact request, scope and actor", async () => {
  const body = { id: assignmentId, request_id: requestId, grant_id: grant, candidate_kind: "apply" };
  const fetch = mock.method(globalThis, "fetch", async () => json(assignment));
  assert.equal((await createOwnerInterviewAssignment("fictional-token", scope, body)).state, "active");
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), body);
  fetch.mock.mockImplementation(async () => json({ ...assignment, grant_id: id(33) }));
  await assert.rejects(createOwnerInterviewAssignment("fictional-token", scope, body));
  await assert.rejects(createOwnerInterviewAssignment("fictional-token", scope, { ...body, interviewer_id: interviewer }));
  const revoked = { ...assignment, state: "revoked", revision: 2, revoked_by: owner, revoked_at: "2026-12-24T12:00:00Z" };
  fetch.mock.mockImplementation(async () => json(revoked));
  assert.equal((await revokeOwnerInterviewAssignment("fictional-token", scope, assignment, requestId)).state, "revoked");
  assert.equal((await revokeOwnerInterviewAssignment("fictional-token", scope, { ...assignment, state: "scope_unavailable" }, requestId)).state, "revoked");
  assert.deepEqual(JSON.parse(fetch.mock.calls.at(-1).arguments[1].body), { client_id: client, job_id: job, request_id: requestId, expected_revision: 1 });
  fetch.mock.mockImplementation(async () => json({ ...revoked, revoked_by: id(88) }));
  await assert.rejects(revokeOwnerInterviewAssignment("fictional-token", scope, assignment, requestId));
});

test("human scorecard and audit history remain exact, scoped and separate", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ items: [score], has_more: false }));
  assert.equal((await listOwnerInterviewScores("fictional-token", scope, framework)).items[0].evaluations[0].rating, 4);
  for (const item of [{ ...score, job_id: id(87) }, { ...score, actor_id: owner }, { ...score, evaluations: [{ ...score.evaluations[0], rating: 80 }] }, { ...score, evaluations: [{ ...score.evaluations[0], competency_name: "Unknown" }] }]) {
    fetch.mock.mockImplementation(async () => json({ items: [item], has_more: false }));
    await assert.rejects(listOwnerInterviewScores("fictional-token", scope, framework));
  }
  fetch.mock.mockImplementation(async () => json({ events: [event], has_more: false }));
  assert.equal((await listOwnerInterviewEvents("fictional-token", scope)).events[0].action, "assigned");
  for (const bad of [{ ...event, client_id: id(86) }, { ...event, actor_id: interviewer }, { ...event, action: "scope_detached", actor_id: owner }, { ...event, action: "score_submitted", actor_id: owner }]) {
    fetch.mock.mockImplementation(async () => json({ events: [bad], has_more: false }));
    await assert.rejects(listOwnerInterviewEvents("fictional-token", scope));
  }
});

test("recovery stores only a scope-hashed opaque assignment ID", async () => {
  const data = new Map(), storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key) };
  const key = await interviewerRecoveryKey(scope, webcrypto);
  assert.match(key, /^m9-interview-pending:[0-9a-f]{64}$/);
  assert.notEqual(key, await interviewerRecoveryKey({ ...scope, interview_id: id(77) }, webcrypto));
  rememberInterviewerRecovery(storage, key, assignmentId);
  assert.equal(readInterviewerRecovery(storage, key), assignmentId);
  assert.ok(!key.includes(owner) && !key.includes(interview));
  assert.deepEqual([...data.values()], [assignmentId]);
  assert.throws(() => rememberInterviewerRecovery(storage, key, id(77)));
  assert.throws(() => clearInterviewerRecovery(storage, key, id(77)));
  assert.equal(readInterviewerRecovery(storage, key), assignmentId);
  clearInterviewerRecovery(storage, key, assignmentId);
  assert.equal(readInterviewerRecovery(storage, key), null);
  rememberInterviewerRecovery(storage, key, assignmentId);
  data.set(key, "fictional invalid data");
  assert.throws(() => readInterviewerRecovery(storage, key));
  assert.throws(() => rememberInterviewerRecovery({ setItem() { throw new Error("unavailable"); } }, key, assignmentId));
});
