// Fictional browser workflow: every application and provider API is mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002";
const CANDIDATE = "10000000-0000-4000-8000-000000000003", OWNER = "10000000-0000-4000-8000-000000000004";
const APP = "10000000-0000-4000-8000-000000000005", ASSESSMENT = "10000000-0000-4000-8000-000000000006";
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }] };
const source = { source_url: "https://www.linkedin.com/in/fictional-person/", source_title: "Fictional Person - Engineer", source_provider: "serper" };
const assessment = { assessment_id: ASSESSMENT, application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1,
  overall_score: 80, coverage: 100, assessment_result: { competencies: [{ competency_name: "Python", score: 80, rationale: "Fictional", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] }] } };
async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let saved = false, stage = "Hunted", linked = null, revision = 0, failSearch = false, denyHistory = false, stageWrites = 0;
  const root = `/clients/${CLIENT}/jobs/${JOB}/hunt`;
  const candidate = () => ({ ...source, source_provider: "recruiter_submitted", id: CANDIDATE, job_id: JOB, status: stage, linked_application_id: linked, link_revision: revision, created_by: OWNER, created_at: "2026-12-23T10:00:00Z" });
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    let data, status = 200;
    if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Data Engineer", location: "Dubai", status: "Active", competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER, screening_questionnaire: questionnaire, screening_revision: 1, screening_competency_revision: 1, screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) { data = {}; status = 404; }
    else if (path === root + "/search") {
      const body = req.postDataJSON(); assert.equal(body.job_title, "Data Engineer"); assert.equal(body.limit, 25);
      await new Promise(resolve => setTimeout(resolve, 250));
      if (failSearch) { status = 503; data = { detail: "Unavailable" }; } else data = { results: [source], requested_limit: 25 };
    } else if (path === root + "/candidates" && req.method() === "POST") {
      assert.deepEqual(req.postDataJSON(), { source_url: source.source_url, source_title: source.source_title });
      data = { candidate: candidate(), created: !saved }; saved = true;
    } else if (path === root + "/candidates") data = { candidates: saved ? [candidate()] : [], has_more: false };
    else if (path === root + `/candidates/${CANDIDATE}/stage`) {
      stageWrites++; const body = req.postDataJSON(); assert.equal(body.expected_stage, "Hunted"); assert.equal(body.new_stage, "Under Review"); assert.equal(body.reason, "Reviewed fictional profile");
      await new Promise(resolve => setTimeout(resolve, 250));
      stage = body.new_stage; data = { stage, event_id: 1 };
    } else if (path === root + `/candidates/${CANDIDATE}/history`) {
      if (denyHistory) { status = 403; data = { detail: "Denied" }; }
      else data = { events: [{ id: 1, action: "stage", previous_value: "Hunted", updated_value: "Under Review", reason: "Reviewed fictional profile", actor_id: OWNER, created_at: "2026-12-23T10:00:00Z" }], has_more: false };
    }
    else if (path === root + `/candidates/${CANDIDATE}/application`) {
      const body = req.postDataJSON(); assert.deepEqual(body, { expected_application_id: null, expected_link_revision: 0, application_id: APP, reason: "Confirmed same person", confirmed_same_person: true });
      linked = APP; revision = 1; data = { linked_application_id: APP, link_revision: 1, event_id: 2 };
    } else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) data = { applications: [{ id: APP, job_id: JOB, candidate_name: "Fictional Applicant", candidate_email: "fixture@example.test", status: "Applied", answers: [{ question_id: 1, answer: "Built a fictional report." }] }], has_more: false };
    else if (path.endsWith(`/${APP}/assessment`)) data = { assessment };
    else if (path.endsWith(`/${APP}/assessment-context`)) data = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, competency_framework: framework };
    else { status = 404; data = {}; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) });
  });
  try {
    await page.goto(url.href, { waitUntil: "domcontentloaded", timeout: 30000 }); await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href, { waitUntil: "domcontentloaded", timeout: 30000 }); await page.getByText("View requisition details").click();
    const hunt = page.getByRole("region", { name: "HUNT candidates" });
    await hunt.getByLabel("Job title").fill("Data Engineer"); await hunt.getByLabel("Maximum results").selectOption("25");
    await hunt.getByRole("button", { name: "Search profiles" }).click(); await hunt.getByRole("status").filter({ hasText: "Searching profiles" }).waitFor();
    await hunt.getByRole("link", { name: "Fictional Person - Engineer" }).waitFor();
    await hunt.getByRole("button", { name: "Select and save" }).click();
    await hunt.getByText("Stage: Hunted", { exact: false }).waitFor();
    await hunt.getByRole("button", { name: "Select and save" }).click();
    await hunt.getByText("This profile was already saved", { exact: false }).waitFor();
    await hunt.getByLabel("Next stage").selectOption("Under Review");
    await hunt.getByRole("button", { name: "Save HUNT stage" }).click(); assert.equal(stageWrites, 0);
    await hunt.getByLabel("Reason", { exact: true }).fill("Reviewed fictional profile");
    await hunt.getByRole("button", { name: "Save HUNT stage" }).click();
    assert.equal(await hunt.getByRole("button", { name: "Search profiles" }).isDisabled(), true);
    await hunt.getByText("Stage: Under Review", { exact: false }).waitFor();
    await hunt.getByRole("button", { name: "Load review history" }).click();
    await hunt.getByText("Reviewed fictional profile", { exact: false }).waitFor();
    await hunt.getByRole("button", { name: "Choose an existing application" }).click();
    await hunt.getByLabel("Application", { exact: true }).selectOption(APP);
    await hunt.getByLabel("Link reason").fill("Confirmed same person");
    await hunt.getByLabel("I confirmed the selected application and this profile represent the same person.").check();
    await hunt.getByRole("button", { name: "Save application link" }).click();
    await hunt.getByText(`Linked application: ${APP}`, { exact: false }).waitFor();
    await hunt.getByText("This identity link was asserted by a recruiter and is not independently verified.", { exact: false }).waitFor();
    await hunt.getByText("Source: recruiter-submitted profile URL and title; both are unverified.", { exact: false }).waitFor();
    await hunt.getByRole("button", { name: "Load assessment" }).click();
    await hunt.getByText("Overall score: 80 / 100").waitFor();
    failSearch = true; await hunt.getByRole("button", { name: "Search profiles" }).click();
    await hunt.getByRole("alert").filter({ hasText: "HUNT request could not be completed" }).waitFor();
    failSearch = false; await hunt.getByRole("button", { name: "Search profiles" }).click();
    assert.equal(await hunt.getByRole("button", { name: "Load review history" }).isDisabled(), true);
    await hunt.getByRole("heading", { name: "Search results" }).waitFor();
    denyHistory = true; await hunt.getByRole("button", { name: "Load review history" }).click();
    await hunt.getByRole("alert").filter({ hasText: "Candidate access is unavailable" }).waitFor();
    assert.equal(await hunt.getByText("Saved profile", { exact: true }).count(), 0);
    assert.equal(await hunt.getByRole("heading", { name: "Search results" }).count(), 0);
    console.log("PASS mocked HUNT search, selection, duplicate, stages, history, assessment link and denied-access workflow");
  } catch (error) { try { console.error((await page.locator("body").innerText({ timeout: 2000 })).slice(0, 3000)); } catch {} console.error("Mocked HUNT browser workflow failed:", error.message); throw error; }
  finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
