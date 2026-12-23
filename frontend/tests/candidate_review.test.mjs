import assert from "node:assert/strict";
import { afterEach, test, mock } from "node:test";
import { CANDIDATE_TRANSITIONS, getCandidateReview, changeCandidateStage, overrideCandidateScore } from "../components/api.js?candidate-review-test";

const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const ASSESSMENT = "10000000-0000-4000-8000-000000000004";
const ACTOR = "10000000-0000-4000-8000-000000000005";
const BASE = `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}`;
const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const review = () => ({ application_id: APP, job_id: JOB, stage: "Screening", assessment_id: ASSESSMENT,
  adjusted_overall_score: 70, adjusted_coverage: 100,
  overrides: [{ competency_name: "Python", score: 70, event_id: 12 }],
  events: [{ id: 12, action: "score_override", assessment_id: ASSESSMENT, competency_name: "Python", previous_value: 80,
    updated_value: 70, reason: "Recruiter reviewed evidence", actor_id: ACTOR, created_at: "2026-12-23T10:00:00Z" }], has_more: false });
afterEach(() => mock.restoreAll());

test("APPLY stages include Under Review and Shortlist without a release action", () => {
  const path = ["Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired"];
  for (let i = 0; i < path.length - 1; i++) {
    assert.ok(CANDIDATE_TRANSITIONS[path[i]].includes(path[i + 1]));
    assert.ok(CANDIDATE_TRANSITIONS[path[i]].includes("Rejected"));
  }
  assert.deepEqual(CANDIDATE_TRANSITIONS.Hired, []);
  assert.deepEqual(CANDIDATE_TRANSITIONS.Rejected, []);
  assert.equal(Object.hasOwn(CANDIDATE_TRANSITIONS, "Hunted"), false);
});

test("loads authenticated and scoped review history", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(review()));
  assert.equal((await getCandidateReview(CLIENT, JOB, APP, "synthetic-token", 50)).stage, "Screening");
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(BASE + "/review?offset=50"));
  assert.equal(options.headers.Authorization, "Bearer synthetic-token");
  assert.equal(options.cache, "no-store");
});

test("stage change sends expected stage and mandatory reason", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ stage: "Under Review", event_id: 13 }));
  await changeCandidateStage(CLIENT, JOB, APP, "token", "Screening", "Under Review", "  Spoke with candidate  ");
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(BASE + "/stage"));
  assert.deepEqual(JSON.parse(options.body), { expected_stage: "Screening", new_stage: "Under Review", reason: "Spoke with candidate" });
  await assert.rejects(changeCandidateStage(CLIENT, JOB, APP, "token", "Applied", "Hired", "reason"));
  await assert.rejects(changeCandidateStage(CLIENT, JOB, APP, "token", "Applied", "Screening", "   "));
  assert.equal(fetch.mock.calls.length, 1);
});

test("override carries latest assessment and event to detect stale changes", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ assessment_id: ASSESSMENT, competency_name: "Python", score: 75, event_id: 13 }));
  await overrideCandidateScore(CLIENT, JOB, APP, "token", ASSESSMENT, "Python", 70, 12, 75, "Human review");
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(BASE + "/score-override"));
  assert.deepEqual(JSON.parse(options.body), { assessment_id: ASSESSMENT, competency_name: "Python", expected_score: 70, expected_event_id: 12, new_score: 75, reason: "Human review" });
  await assert.rejects(overrideCandidateScore(CLIENT, JOB, APP, "token", ASSESSMENT, "Python", 70, 12, 75, "  "));
  await assert.rejects(overrideCandidateScore(CLIENT, JOB, APP, "token", ASSESSMENT, "Python", 70, 12, 101, "reason"));
  assert.equal(fetch.mock.calls.length, 1);
});

test("rejects malformed or cross-application history and surfaces conflicts", async () => {
  const bad = review(); bad.application_id = ASSESSMENT;
  const fetch = mock.method(globalThis, "fetch", async () => json(bad));
  await assert.rejects(getCandidateReview(CLIENT, JOB, APP, "token"), /Invalid candidate review/);
  bad.application_id = APP; bad.events[0].actor_id = "invalid";
  await assert.rejects(getCandidateReview(CLIENT, JOB, APP, "token"), /Invalid candidate review/);
  fetch.mock.mockImplementation(async () => json({ detail: "Changed" }, 409));
  await assert.rejects(changeCandidateStage(CLIENT, JOB, APP, "token", "Applied", "Screening", "reason"), err => err.status === 409);
});

test("rejects inconsistent adjusted score or coverage", async () => {
  const bad = review();
  bad.adjusted_coverage = 60;
  mock.method(globalThis, "fetch", async () => json(bad));
  await assert.rejects(getCandidateReview(CLIENT, JOB, APP, "token"), /Invalid candidate review/);
  bad.adjusted_overall_score = null;
  assert.equal((await getCandidateReview(CLIENT, JOB, APP, "token")).adjusted_coverage, 60);
  bad.assessment_id = null;
  await assert.rejects(getCandidateReview(CLIENT, JOB, APP, "token"), /Invalid candidate review/);
});
