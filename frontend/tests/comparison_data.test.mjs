import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { comparisonCriteriaDiffer, loadComparison, observedComparisonScope } from "../components/comparisonData.js";

const client = "10000000-0000-4000-8000-000000000001";
const job = "10000000-0000-4000-8000-000000000002";
const application = "10000000-0000-4000-8000-000000000003";
const hunt = "10000000-0000-4000-8000-000000000004";
const applyAssessmentId = "10000000-0000-4000-8000-000000000005";
const huntAssessmentId = "10000000-0000-4000-8000-000000000006";
const selections = [{ kind: "apply", id: application }, { kind: "hunt", id: hunt }];
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 60 }, { name: "SQL", description: "Data", weight: 40 }] };
const context = { application_id: application, job_id: job, competency_revision: 1, screening_revision: 2, competency_framework: framework };
const entries = [
  { competency_name: "Python", score: 80, rationale: "Fictional example", evidence: [{ source: "screening", question_id: 1, quote: "Built a report" }], missing_evidence: [] },
  { competency_name: "SQL", score: null, rationale: "Not evidenced", evidence: [], missing_evidence: ["SQL example"] },
];
const assessment = { model_id: "fictional-mock-only", assessment_id: applyAssessmentId, application_id: application, job_id: job, competency_revision: 1, screening_revision: 2,
  overall_score: null, coverage: 60, assessment_result: { competencies: entries } };
const review = { application_id: application, job_id: job, stage: "Applied", assessment_id: applyAssessmentId,
  overrides: [{ competency_name: "SQL", score: 70, event_id: 1 }], events: [], has_more: false, adjusted_overall_score: 76, adjusted_coverage: 100 };
const huntEvidence = "Built a fictional report.";
const huntAssessment = { assessment_id: huntAssessmentId, candidate_id: hunt, job_id: job, competency_revision: 1, version: 1,
  generated_by: client, generated_at: "2026-12-23T10:00:00Z", model_id: "fixture", rubric_version: "v1", competency_framework: framework,
  evidence_source: "recruiter_submitted_unverified", evidence_text: huntEvidence, overall_score: null, coverage: 60,
  assessment_result: { competencies: [
    { competency_name: "Python", score: 80, rationale: "Fictional example", evidence: [{ source: "recruiter_submitted_unverified", question_id: null, quote: huntEvidence }], missing_evidence: [] },
    entries[1],
  ] } };
const huntResult = { assessment: huntAssessment, overrides: [], events: [], has_more: false, is_latest: true, adjusted_overall_score: null, adjusted_coverage: 60 };
const json = (value, status = 200) => new Response(JSON.stringify(value), { status });

function fetchFixture(changes = {}) {
  return mock.method(globalThis, "fetch", async url => {
    if (url.includes("/hunt/candidates/")) return changes.hunt ?? json(huntResult);
    if (url.endsWith("/assessment-context")) return changes.context ?? json(context);
    if (url.includes("/review?")) return changes.review ?? json(review);
    if (url.endsWith("/assessment")) return changes.assessment ?? json({ assessment });
    throw new Error("Unexpected network request");
  });
}
afterEach(() => mock.restoreAll());

test("flags same-named captured criteria with different weights or definitions", () => {
  const item = { assessment: {}, framework };
  const changed = (description, weight) => ({ assessment: {}, framework: { competencies: [{ name: "Python", description, weight }] } });
  assert.equal(comparisonCriteriaDiffer([item, changed("Programming", 60)], "Python"), false);
  assert.equal(comparisonCriteriaDiffer([item, changed("Different work", 60)], "Python"), true);
  assert.equal(comparisonCriteriaDiffer([item, changed("Programming", 40)], "Python"), true);
  assert.equal(comparisonCriteriaDiffer([item, { assessment: null, framework }], "Python"), false);
});

test("scope identity rejects stale responses after scope or epoch ABA", () => {
  const epochA = {}, epochB = {};
  const first = observedComparisonScope(null, "A", epochA);
  assert.equal(observedComparisonScope(first, "A", epochA), first);
  const second = observedComparisonScope(first, "B", epochA);
  const restored = observedComparisonScope(second, "A", epochA);
  assert.notEqual(restored, first);
  const switchedEpoch = observedComparisonScope(restored, "A", epochB);
  assert.notEqual(observedComparisonScope(switchedEpoch, "A", epochA), restored);
});

test("mixed comparison uses authenticated scoped existing APIs and retains separate AI and human scores", async () => {
  const fetch = fetchFixture();
  const [applied, sourced] = await loadComparison(client, job, "fictional-token", selections);
  assert.equal(applied.assessment.assessment_result.competencies[1].score, null);
  assert.equal(applied.assessment.overall_score, null);
  assert.equal(applied.overrides[0].score, 70);
  assert.equal(applied.adjusted_overall_score, 76);
  assert.equal(sourced.assessment.evidence_source, "recruiter_submitted_unverified");
  assert.equal(sourced.assessment.assessment_result.competencies[0].evidence[0].quote, huntEvidence);
  assert.equal(sourced.adjusted_overall_score, null);
  assert.equal(sourced.framework.competencies[0].weight, 60);
  assert.equal(fetch.mock.callCount(), 4);
  for (const call of fetch.mock.calls) {
    const [url, options] = call.arguments;
    assert.ok(url.includes(`/clients/${client}/jobs/${job}/`));
    assert.equal(options.headers.Authorization, "Bearer fictional-token");
    assert.equal(options.cache, "no-store");
    assert.ok(!url.includes("/search"));
  }
});

test("APPLY comparison retains only its captured questionnaire context", async () => {
  const questionnaire = {questions:[{competency_name:"Python",question:"Describe a fictional project.",evaluation_guidance:"Look for examples."}]};
  fetchFixture({context:json({...context,screening_questionnaire:questionnaire})});
  const [applied, sourced] = await loadComparison(client, job, "fictional-token", selections);
  assert.equal(applied.screeningQuestions[0].question, "Describe a fictional project.");
  assert.equal(sourced.screeningQuestions, undefined);
});

test("no assessment remains null rather than generating scores or evidence", async () => {
  fetchFixture({ assessment: json({ assessment: null }), review: json({ ...review, assessment_id: null, overrides: [], adjusted_overall_score: null, adjusted_coverage: null }),
    hunt: json({ assessment: null, overrides: [], events: [], has_more: false, is_latest: false, adjusted_overall_score: null, adjusted_coverage: null }) });
  const results = await loadComparison(client, job, "fictional-token", selections);
  for (const item of results) {
    assert.equal(item.assessment, null);
    assert.equal(item.framework, null);
    assert.equal(item.adjusted_overall_score, null);
    assert.equal(item.adjusted_coverage, null);
    assert.deepEqual(item.overrides, []);
  }
});

test("APPLY assessment and review must refer to the same version including absent assessment", async () => {
  const fetch = fetchFixture({ review: json({ ...review, assessment_id: huntAssessmentId }) });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === 409);
  fetch.mock.mockImplementation(async url => {
    if (url.includes("/hunt/candidates/")) return json(huntResult);
    if (url.includes("/review?")) return json(review);
    return json({ assessment: null });
  });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === 409);
});

test("rejects human overrides that do not belong to the captured framework", async () => {
  fetchFixture({ review: json({ ...review, overrides: [{ competency_name: "Foreign", score: 90, event_id: 1 }] }) });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), /Invalid comparison overrides/);
});

test("binds an override reason to the exact assessment, competency, score and event", async () => {
  const event = { id: 1, action: "score_override", assessment_id: applyAssessmentId, competency_name: "SQL", previous_value: null, updated_value: 70, actor_id: client, reason: "Fictional reviewer rationale", created_at: "2026-12-23T10:00:00Z" };
  const fetch = fetchFixture({ review: json({ ...review, events: [event] }) });
  const [applied] = await loadComparison(client, job, "fictional-token", selections);
  assert.equal(applied.overrides[0].event.reason, event.reason);
  for (const bad of [{ ...event, competency_name: "Python" }, { ...event, assessment_id: huntAssessmentId }, { ...event, updated_value: 69 }]) {
    fetch.mock.mockImplementation(async url => {
      if (url.includes("/hunt/candidates/")) return json(huntResult);
      if (url.endsWith("/assessment-context")) return json(context);
      if (url.includes("/review?")) return json({ ...review, events: [bad] });
      if (url.endsWith("/assessment")) return json({ assessment });
      throw new Error("Unexpected network request");
    });
    await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === 409);
  }
});

test("HUNT override audit provenance is bound to its own captured assessment", async () => {
  const event = { id: 7, assessment_id: huntAssessmentId, competency_name: "Python", previous_value: 80, updated_value: 70, actor_id: client, reason: "Fictional HUNT review", created_at: "2026-12-23T10:00:00Z" };
  const data = { ...huntResult, overrides: [{ competency_name: "Python", score: 70, event_id: 7 }], events: [event] };
  const fetch = fetchFixture({ hunt: json(data) });
  const [, sourced] = await loadComparison(client, job, "fictional-token", selections);
  assert.equal(sourced.overrides[0].event.reason, event.reason);
  fetch.mock.mockImplementation(async url => {
    if (url.includes("/hunt/candidates/")) return json({ ...data, events: [{ ...event, assessment_id: applyAssessmentId }] });
    if (url.endsWith("/assessment-context")) return json(context);
    if (url.includes("/review?")) return json(review);
    if (url.endsWith("/assessment")) return json({ assessment });
    throw new Error("Unexpected network request");
  });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === 409);
});

test("an override whose audit event is outside the loaded page retains an explicit unavailable provenance", async () => {
  fetchFixture();
  const [applied] = await loadComparison(client, job, "fictional-token", selections);
  assert.equal(applied.overrides[0].event, null);
});

test("does not suppress the HUNT development gate or access-denial errors", async () => {
  const fetch = fetchFixture({ hunt: json({ detail: "Unavailable" }, 503) });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === 503);
  for (const status of [401, 403, 404]) {
    fetch.mock.mockImplementation(async url => url.includes("/hunt/candidates/") ? json({ detail: "Unavailable" }, 503) : json({ detail: "Denied" }, status));
    await assert.rejects(loadComparison(client, job, "fictional-token", selections), error => error.status === status);
  }
});

test("propagates an access denial immediately even while another request remains held", async () => {
  let release;
  let timeout;
  const held = new Promise(resolve => { release = resolve; });
  mock.method(globalThis, "fetch", async url => {
    if (url.includes("/hunt/candidates/")) return json({ detail: "Unavailable" }, 503);
    if (url.includes("/review?")) return held;
    return json({ detail: "Denied" }, 401);
  });
  try {
    const outcome = await Promise.race([
      loadComparison(client, job, "fictional-token", selections).then(() => "unexpected success", error => error.status),
      new Promise(resolve => { timeout = setTimeout(() => resolve("timed out"), 500); }),
    ]);
    assert.equal(outcome, 401);
  } finally {
    clearTimeout(timeout);
    release(json(review));
  }
});

test("hung comparison times out; cancellation also clears its deadline", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const held = new Promise(() => {});
  const fetch = mock.method(globalThis, "fetch", async () => held);
  const timed = loadComparison(client, job, "fictional-token", selections);
  t.mock.timers.tick(15000);
  await assert.rejects(timed, error => error.code === "COMPARISON_TIMEOUT");

  const controller = new AbortController();
  const cancelled = loadComparison(client, job, "fictional-token", selections, { signal: controller.signal });
  controller.abort();
  await assert.rejects(cancelled, error => error.name === "AbortError");
  t.mock.timers.tick(15000);

  const before = fetch.mock.callCount();
  await assert.rejects(loadComparison(client, job, "fictional-token", selections, { signal: controller.signal }), error => error.name === "AbortError");
  assert.equal(fetch.mock.callCount(), before);
});

test("rejects fabricated HUNT citations and unsupported evidence sources", async () => {
  const bad = structuredClone(huntResult);
  bad.assessment.assessment_result.competencies[0].evidence[0].quote = "A search snippet";
  fetchFixture({ hunt: json(bad) });
  await assert.rejects(loadComparison(client, job, "fictional-token", selections), /Invalid HUNT assessment/);
});

test("rejects bad selection counts, duplicates, foreign fields and credentials before fetching", async () => {
  const fetch = fetchFixture();
  for (const bad of [[], [selections[0]], [selections[0], selections[0]], [{ kind: "hunt", id: hunt, source_title: "Not evidence" }, selections[0]], [{ kind: "apply", id: "bad" }, selections[1]]]) {
    await assert.rejects(loadComparison(client, job, "fictional-token", bad));
  }
  await assert.rejects(loadComparison(client, job, "", selections));
  assert.equal(fetch.mock.callCount(), 0);
});
