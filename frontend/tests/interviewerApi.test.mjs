import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { getInterviewerAssignment, interviewerUiAllowed, listInterviewerAssignments, listInterviewerScorecards, submitInterviewerScorecard, validateAssignedInterview } from "../components/interviewerApi.js";

const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [client, job, interview, grant, interviewer, owner, assignmentId, candidate, questionA, questionB, requestId] = Array.from({ length: 11 }, (_, i) => id(i + 1));
const assignment = { id: assignmentId, client_id: client, job_id: job, interview_id: interview, grant_id: grant, interviewer_id: interviewer, candidate_kind: "apply", state: "active", revision: 1, created_by: owner, created_at: "2026-12-24T10:00:00Z", revoked_by: null, revoked_at: null };
const guide = { id: interview, candidate_kind: "apply", candidate_id: candidate, status: "scheduled", scheduled_at: "2026-12-29T10:00:00Z", duration_minutes: 60, questions: [{ id: questionA, competency_name: "Planning", question: "Describe a fictional project." }, { id: questionB, competency_name: "Delivery", question: "Describe a fictional result." }], framework_revision: 1, framework: { competencies: [{ name: "Planning", description: "Fictional planning", weight: 50 }, { name: "Delivery", description: "Fictional delivery", weight: 50 }] }, framework_approved_at: "2026-12-24T09:00:00Z", framework_approved_by: owner };
const evaluation = { competency_name: "Planning", rating: 4, evidence: "A fictional example.", note: "" };
const score = { assignment_id: assignmentId, interview_id: interview, client_id: client, job_id: job, candidate_kind: "apply", interviewer_id: interviewer, revision: 1, request_id: requestId, actor_id: interviewer, created_at: "2026-12-24T11:00:00Z", evaluations: [evaluation] };
const current = { assignment, interview: guide, scorecard: null };
const body = { request_id: requestId, expected_revision: 0, candidate_kind: "apply", evaluations: [evaluation] };
const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json" } });
afterEach(() => mock.restoreAll());

test("interviewer UI requires explicit local-only opt-in", () => {
  const local = { href: "http://127.0.0.1:13191/interviewer" };
  assert.equal(interviewerUiAllowed(local, false, "http://127.0.0.1:18080", false), false);
  assert.equal(interviewerUiAllowed(local, true, "http://127.0.0.1:18080", false), true);
  for (const [front, api, staged] of [[{ href: "https://example.test/interviewer" }, "http://127.0.0.1:18080", false], [local, "https://example.test", false], [local, "http://127.0.0.1:18080/proxy", false], [local, "http://127.0.0.1:18080", true]]) assert.equal(interviewerUiAllowed(front, true, api, staged), false);
});

test("lists only bounded active assignments in the requested candidate kind", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ items: [assignment], has_more: false }));
  assert.equal((await listInterviewerAssignments("fictional-token", "apply")).items[0].id, assignmentId);
  assert.equal(fetch.mock.calls[0].arguments[1].headers.Authorization, "Bearer fictional-token");
  assert.equal(fetch.mock.calls[0].arguments[1].cache, "no-store");
  for (const data of [{ items: [{ ...assignment, candidate_kind: "hunt" }], has_more: false }, { items: [{ ...assignment, state: "revoked", revision: 2, revoked_by: owner, revoked_at: assignment.created_at }], has_more: false }, { items: [assignment, assignment], has_more: false }, { items: [], has_more: false, extra: true }]) {
    fetch.mock.mockImplementation(async () => json(data)); await assert.rejects(listInterviewerAssignments("fictional-token", "apply"));
  }
});

test("assigned guide validates scope and accepts a partial scorecard", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ ...current, scorecard: score }));
  assert.equal((await getInterviewerAssignment("fictional-token", assignmentId, "apply")).scorecard.evaluations.length, 1);
  for (const bad of [{ ...current, assignment: { ...assignment, id: id(99) } }, { ...current, interview: { ...guide, framework_approved_by: interviewer } }, { ...current, interview: { ...guide, questions: [guide.questions[0]] } }, { ...current, scorecard: { ...score, client_id: id(99) } }, { ...current, scorecard: { ...score, evaluations: [{ ...evaluation, competency_name: "Unknown" }] } }]) {
    fetch.mock.mockImplementation(async () => json(bad)); await assert.rejects(getInterviewerAssignment("fictional-token", assignmentId, "apply"));
  }
});

test("scorecard submission preserves partial human evidence and exact retry identity", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(score));
  const saved = await submitInterviewerScorecard("fictional-token", current, body);
  assert.equal(saved.revision, 1);
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), body);
  assert.deepEqual(Object.keys(JSON.parse(fetch.mock.calls[0].arguments[1].body)).sort(), ["candidate_kind", "evaluations", "expected_revision", "request_id"]);
  for (const bad of [{ ...body, evaluations: [] }, { ...body, evaluations: [{ ...evaluation, rating: 0 }] }, { ...body, evaluations: [{ ...evaluation, evidence: "\u202e" }] }, { ...body, evaluations: [evaluation, evaluation] }, { ...body, evaluations: [{ ...evaluation, competency_name: "Unknown" }] }, { ...body, evaluations: [{ ...evaluation, automatic_decision: true }] }]) await assert.rejects(submitInterviewerScorecard("fictional-token", current, bad));
  fetch.mock.mockImplementation(async () => json({ ...score, request_id: id(99) })); await assert.rejects(submitInterviewerScorecard("fictional-token", current, body));
  fetch.mock.mockImplementation(async () => json({ detail: "Unavailable" }, 403)); await assert.rejects(submitInterviewerScorecard("fictional-token", current, body), error => error.status === 403);
});

test("assignment and scorecard reject extra data and mismatched actors", () => {
  assert.throws(() => validateAssignedInterview({ ...current, interview: { ...guide, notes: "Not shared" } }, { id: assignmentId, kind: "apply" }));
  assert.throws(() => validateAssignedInterview({ ...current, interview: { ...guide, status: "cancelled" } }, { id: assignmentId, kind: "apply" }));
  assert.throws(() => validateAssignedInterview({ ...current, scorecard: { ...score, actor_id: owner } }, { id: assignmentId, kind: "apply" }));
});

test("history returns only versions for the assigned interview", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ items: [score], has_more: false }));
  assert.equal((await listInterviewerScorecards("fictional-token", current)).items[0].revision, 1);
  assert.ok(fetch.mock.calls[0].arguments[0].includes(`/assignments/${assignmentId}/history?candidate_kind=apply&offset=0`));
  for (const data of [{ items: [{ ...score, interview_id: id(99) }], has_more: false }, { items: [score, score], has_more: false }, { items: [score], has_more: "no" }]) {
    fetch.mock.mockImplementation(async () => json(data)); await assert.rejects(listInterviewerScorecards("fictional-token", current));
  }
});
