import assert from "node:assert/strict";
import { afterEach, test, mock } from "node:test";
// Keep this module instance separate from suites configuring the API at import time.
import { generateApplicationAssessment, getApplicationAssessment } from "../components/api.js?assessment-test";

const client = "10000000-0000-4000-8000-000000000001";
const job = "10000000-0000-4000-8000-000000000002";
const app = "10000000-0000-4000-8000-000000000003";
const context = { application_id: app, job_id: job, competency_revision: 1, screening_revision: 2,
  screening_questionnaire: { questions: [{ competency_name: "Python", question: "Describe a fictional project.", evaluation_guidance: "Look for examples." }] },
  competency_framework: { competencies: [
    { name: "Python", description: "Programming", weight: 60 },
    { name: "SQL", description: "Data", weight: 40 },
  ] } };
const assessment = { model_id: "fictional-mock-only", application_id: app, job_id: job, competency_revision: 1, screening_revision: 2,
  overall_score: null, coverage: 60, assessment_result: { competencies: [
    { competency_name: "Python", score: 80, rationale: "Relevant work", evidence: [{ source: "screening", question_id: 1, quote: "Built a report" }], missing_evidence: [] },
    { competency_name: "SQL", score: null, rationale: "Insufficient evidence", evidence: [], missing_evidence: ["SQL example"] },
  ] } };
const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
afterEach(() => mock.restoreAll());

test("application generation uses a request ID and verifies the returned identity", async () => {
  const id = "10000000-0000-4000-8000-000000000004";
  const fetch = mock.method(globalThis, "fetch", async () => json({ assessment: { ...assessment, assessment_id: id } }));
  await generateApplicationAssessment(client, job, app, "demo-token", id);
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(`/applications/${app}/assessment/generate`));
  assert.deepEqual(JSON.parse(options.body), { request_id: id });
  fetch.mock.mockImplementation(async () => json({ assessment: { ...assessment, assessment_id: id, application_id: id } }));
  await assert.rejects(generateApplicationAssessment(client, job, app, "demo-token", id), /could not be confirmed/);
});

test("assessment and captured context use authenticated scoped requests", async () => {
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json(context) : json({ assessment }));
  const result = await getApplicationAssessment(client, job, app, "demo-token");
  assert.equal(result.assessment.overall_score, null);
  assert.equal(result.assessment.coverage, 60);
  assert.equal(result.framework.competencies[0].weight, 60);
  assert.equal(result.screeningQuestions[0].question, "Describe a fictional project.");
  assert.equal(fetch.mock.calls.length, 2);
  for (const call of fetch.mock.calls) {
    assert.match(call.arguments[0], new RegExp(`/clients/${client}/jobs/${job}/applications/${app}/assessment`));
    assert.equal(call.arguments[1].headers.Authorization, "Bearer demo-token");
    assert.equal(call.arguments[1].cache, "no-store");
  }
});

test("missing, malformed or foreign questionnaire does not invent citation context", async () => {
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json(context) : json({ assessment }));
  for (const screening_questionnaire of [undefined, {questions:[]}, {questions:[{competency_name:"Other", question:"Wrong question", evaluation_guidance:"Examples"}]}]) {
    fetch.mock.mockImplementation(async url => url.endsWith("assessment-context") ? json({...context, screening_questionnaire}) : json({assessment}));
    assert.equal((await getApplicationAssessment(client, job, app, "demo-token")).screeningQuestions, null);
  }
});

test("empty assessment skips context and missing credentials never send a request", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ assessment: null }));
  assert.equal(await getApplicationAssessment(client, job, app, "demo-token"), null);
  await assert.rejects(getApplicationAssessment(client, job, app, ""), /Authentication/);
  assert.equal(fetch.mock.calls.length, 1);
});

test("rejects mismatched captured revision and preserves API authorization errors", async () => {
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json({ ...context, screening_revision: 3 }) : json({ assessment }));
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
  fetch.mock.mockImplementation(async () => json({ detail: "Not found" }, 404));
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), err => err.status === 404);
});

test("rejects unsupported evidence and incomplete score representations", async () => {
  const bad = structuredClone(assessment);
  bad.assessment_result.competencies[0].evidence[0].source = "invented";
  mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json(context) : json({ assessment: bad }));
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
});

test("rejects mismatched application identity and incomplete scored evidence", async () => {
  const bad = structuredClone(assessment);
  bad.application_id = "10000000-0000-4000-8000-000000000099";
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json(context) : json({ assessment: bad }));
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
  bad.application_id = app;
  bad.assessment_result.competencies[0].evidence = [];
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
  assert.equal(fetch.mock.callCount(), 4);
});


test("assessment retrieval refuses missing or malformed model provenance", async () => {
  const bad = { ...assessment, model_id: undefined };
  const fetch = mock.method(globalThis, "fetch", async url => url.endsWith("assessment-context") ? json(context) : json({ assessment: bad }));
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
  bad.model_id = "x".repeat(121);
  await assert.rejects(getApplicationAssessment(client, job, app, "demo-token"), /Invalid assessment/);
  bad.model_id = "fictional-mock-only";
  assert.equal((await getApplicationAssessment(client, job, app, "demo-token")).assessment.model_id, "fictional-mock-only");
});
