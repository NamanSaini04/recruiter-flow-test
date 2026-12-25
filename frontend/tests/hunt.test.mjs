import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { HUNT_TRANSITIONS, searchHunt, listHunt, saveHunt, changeHuntStage, linkHuntApplication, getHuntHistory } from "../components/api.js?hunt-test";

const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002";
const CANDIDATE = "10000000-0000-4000-8000-000000000003", OWNER = "10000000-0000-4000-8000-000000000004", APP = "10000000-0000-4000-8000-000000000005";
const source = { source_url: "https://www.linkedin.com/in/fictional-person/", source_title: "Fictional person - Engineer", source_provider: "serper" };
const candidate = { ...source, source_provider: "recruiter_submitted", id: CANDIDATE, job_id: JOB, status: "Hunted", linked_application_id: null, link_revision: 0, created_by: OWNER, created_at: "2026-12-23T10:00:00Z" };
const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => mock.restoreAll());

test("HUNT supports the confirmed path without auto-release", () => {
  const path = ["Hunted", "Under Review", "Interview", "Shortlist", "Offer", "Hired"];
  for (let i = 0; i < path.length - 1; i++) { assert.ok(HUNT_TRANSITIONS[path[i]].includes(path[i + 1])); assert.ok(HUNT_TRANSITIONS[path[i]].includes("Rejected")); }
  assert.deepEqual(HUNT_TRANSITIONS.Hired, []);
});

test("search passes filters and validates source results", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ results: [source], requested_limit: 25 }));
  const filters = { job_title: "Engineer", location: "Dubai", target_companies: "Fictional", keywords: "Python", relevant_experience: "data", limit: 25 };
  assert.deepEqual((await searchHunt(CLIENT, JOB, "token", filters)).results, [source]);
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.ok(path.endsWith(`/clients/${CLIENT}/jobs/${JOB}/hunt/search`));
  assert.equal(options.headers.Authorization, "Bearer token"); assert.deepEqual(JSON.parse(options.body), filters);
  fetch.mock.mockImplementation(async () => json({ results: [{ ...source, source_url: "https://evil.test/" }], requested_limit: 25 }));
  await assert.rejects(searchHunt(CLIENT, JOB, "token", filters), /Invalid search response/);
  for (const title of ["Fictional\u202ePerson", "Fictional\u0085Person"]) {
    fetch.mock.mockImplementation(async () => json({ results: [{ ...source, source_title: title }], requested_limit: 25 }));
    await assert.rejects(searchHunt(CLIENT, JOB, "token", filters), /Invalid search response/);
    await assert.rejects(saveHunt(CLIENT, JOB, "token", { ...source, source_title: title }), /Invalid profile/);
  }
});

test("selection handles duplicates and checks job isolation", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ candidate, created: false }));
  assert.equal((await saveHunt(CLIENT, JOB, "token", source)).created, false);
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), { source_url: source.source_url, source_title: source.source_title });
  fetch.mock.mockImplementation(async () => json({ candidates: [{ ...candidate, job_id: APP }], has_more: false }));
  await assert.rejects(listHunt(CLIENT, JOB, "token"), /Invalid candidate response/);
});

test("saved HUNT titles use Unicode code point limits consistently with the backend", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({candidates:[{...candidate, source_title:"🛠".repeat(200)}],has_more:false}));
  assert.equal((await listHunt(CLIENT, JOB, "token")).candidates.length, 1);
  fetch.mock.mockImplementation(async () => json({candidates:[{...candidate, source_title:"🛠".repeat(201)}],has_more:false}));
  await assert.rejects(listHunt(CLIENT, JOB, "token"), /Invalid candidate response/);
});

test("stage and explicit application link carry concurrency controls", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({ stage: "Under Review", event_id: 1 }));
  await changeHuntStage(CLIENT, JOB, CANDIDATE, "token", "Hunted", "Under Review", " Reviewed ");
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), { expected_stage: "Hunted", new_stage: "Under Review", reason: "Reviewed" });
  await assert.rejects(changeHuntStage(CLIENT, JOB, CANDIDATE, "token", "Hunted", "Hired", "reason"));
  fetch.mock.mockImplementation(async () => json({ linked_application_id: APP, link_revision: 1, event_id: 2 }));
  await assert.rejects(linkHuntApplication(CLIENT, JOB, CANDIDATE, "token", null, 0, APP, "Matched by recruiter", false));
  await linkHuntApplication(CLIENT, JOB, CANDIDATE, "token", null, 0, APP, "Matched by recruiter", true);
  assert.equal(JSON.parse(fetch.mock.calls[1].arguments[1].body).expected_link_revision, 0);
  assert.equal(JSON.parse(fetch.mock.calls[1].arguments[1].body).confirmed_same_person, true);
  await assert.rejects(linkHuntApplication(CLIENT, JOB, CANDIDATE, "token", null, -1, APP, "reason", true));
});

test("history validates actor and rejects invalid responses", async () => {
  const event = { id: 1, action: "stage", previous_value: "Hunted", updated_value: "Under Review", reason: "Reviewed", actor_id: OWNER, created_at: "2026-12-23T10:00:00Z" };
  const fetch = mock.method(globalThis, "fetch", async () => json({ events: [event], has_more: false }));
  assert.equal((await getHuntHistory(CLIENT, JOB, CANDIDATE, "token")).events.length, 1);
  fetch.mock.mockImplementation(async () => json({ events: [{ ...event, actor_id: "bad" }], has_more: false }));
  await assert.rejects(getHuntHistory(CLIENT, JOB, CANDIDATE, "token"), /Invalid history response/);
});
