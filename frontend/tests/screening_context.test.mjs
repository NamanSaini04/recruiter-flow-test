import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { getCapturedScreeningQuestions } from "../components/screeningContext.js";

const client = "10000000-0000-4000-8000-000000000001";
const job = "10000000-0000-4000-8000-000000000002";
const app = "10000000-0000-4000-8000-000000000003";
const context = { application_id: app, job_id: job, screening_revision: 3,
  screening_questionnaire: { questions: [{ competency_name: "Python", question: "What did you build?", evaluation_guidance: "Look for examples." }] } };
const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
afterEach(() => mock.restoreAll());

test("captured screening questions use the authenticated application context", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json(context));
  assert.deepEqual(await getCapturedScreeningQuestions(client, job, app, "fictional-token", 3, 1), ["What did you build?"]);
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(`/clients/${client}/jobs/${job}/applications/${app}/assessment-context`));
  assert.equal(options.headers.Authorization, "Bearer fictional-token");
  assert.equal(options.cache, "no-store");
});

test("mismatched scope, revision or answer count never returns question text", async () => {
  let response = context;
  const fetch = mock.method(globalThis, "fetch", async () => json(response));
  for (const patch of [{ application_id: client }, { job_id: client }, { screening_revision: 2 },
    { screening_questionnaire: null }, { screening_questionnaire: { questions: [] } }]) {
    response = { ...context, ...patch };
    await assert.rejects(getCapturedScreeningQuestions(client, job, app, "fictional-token", 3, 1));
  }
  response = context;
  await assert.rejects(getCapturedScreeningQuestions(client, job, app, "fictional-token", 3, 2));
  const count = fetch.mock.callCount();
  for (const revision of [undefined, 0, "3", -1]) {
    await assert.rejects(getCapturedScreeningQuestions(client, job, app, "fictional-token", revision, 1));
  }
  assert.equal(fetch.mock.callCount(), count);
});

test("authorization failures remain distinguishable for clearing applicant access", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ detail: "Unavailable" }, 403));
  await assert.rejects(getCapturedScreeningQuestions(client, job, app, "fictional-token", 3, 1), err => err.status === 403);
  fetch.mock.mockImplementation(async () => json({ detail: "Unavailable" }, 404));
  await assert.rejects(getCapturedScreeningQuestions(client, job, app, "fictional-token", 3, 1), err => err.status === 404);
});
