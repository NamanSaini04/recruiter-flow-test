import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { generateHuntAssessment, getHuntAssessment, overrideHuntScore } from "../components/api.js?hunt-assessment-test";
const C = "10000000-0000-4000-8000-000000000001", J = "10000000-0000-4000-8000-000000000002", H = "10000000-0000-4000-8000-000000000003";
const A = "10000000-0000-4000-8000-000000000004", R = "10000000-0000-4000-8000-000000000005";
const evidence = "Built a fictional Python report.";
const assessment = { assessment_id: A, candidate_id: H, job_id: J, competency_revision: 1, version: 1, generated_by: C, generated_at: "2026-12-23T10:00:00Z", model_id: "fixture", rubric_version: "v1", competency_framework: { competencies: [{ name: "Python", description: "Programming", weight: 100 }] }, evidence_source: "recruiter_submitted_unverified", evidence_text: evidence, overall_score: 80, coverage: 100, assessment_result: { competencies: [{ competency_name: "Python", score: 80, rationale: "Fictional example", evidence: [{ source: "recruiter_submitted_unverified", question_id: null, quote: evidence }], missing_evidence: [] }] } };
const result = { assessment, overrides: [], events: [], has_more: false, is_latest: true, adjusted_overall_score: 80, adjusted_coverage: 100 };
const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
afterEach(() => mock.restoreAll());
test("HUNT generation needs supplied evidence and both explicit affirmations", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ assessment: { ...assessment, assessment_id: R } }));
  await assert.rejects(generateHuntAssessment(C, J, H, "token", R, evidence, true, false));
  assert.equal(fetch.mock.callCount(), 0);
  await generateHuntAssessment(C, J, H, "token", R, evidence, true, true);
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(`/hunt/candidates/${H}/assessment`));
  assert.equal(options.headers.Authorization, "Bearer token");
  assert.deepEqual(JSON.parse(options.body), { request_id: R, evidence_text: evidence, evidence_attested: true, not_search_snippet: true });
});
test("HUNT assessment accepts only matching candidate and cited supplied evidence", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(result));
  assert.equal((await getHuntAssessment(C, J, H, "token")).assessment.overall_score, 80);
  const bad = structuredClone(result);
  bad.assessment.assessment_result.competencies[0].evidence[0].source = "serper";
  fetch.mock.mockImplementation(async () => json(bad));
  await assert.rejects(getHuntAssessment(C, J, H, "token"), /Invalid HUNT assessment/);
  bad.assessment.assessment_result.competencies[0].evidence[0].source = "recruiter_submitted_unverified";
  bad.assessment.assessment_result.competencies[0].evidence[0].quote = "Fabricated";
  await assert.rejects(getHuntAssessment(C, J, H, "token"), /Invalid HUNT assessment/);
  bad.assessment.candidate_id = R;
  await assert.rejects(getHuntAssessment(C, J, H, "token"), /Invalid HUNT assessment/);
});
test("HUNT override sends expected assessment, score and event for stale-write detection", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ assessment_id: A, competency_name: "Python", score: 70, event_id: 2 }));
  await overrideHuntScore(C, J, H, "token", A, "Python", 80, null, 70, " Reviewed ");
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), { assessment_id: A, competency_name: "Python", expected_score: 80, expected_event_id: null, new_score: 70, reason: "Reviewed" });
  await assert.rejects(overrideHuntScore(C, J, H, "token", A, "Python", 80, null, 70, " "));
});
