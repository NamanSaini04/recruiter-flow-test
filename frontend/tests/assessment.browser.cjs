// Browser integration test with entirely fictional fixtures and mocked HTTP APIs.
// Run with Playwright available to Node and the frontend dev server at TEST_URL.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const LINK = "10000000-0000-4000-8000-000000000004";
const OWNER = "10000000-0000-4000-8000-000000000005";
const questions = [{ competency_name: "Python", question: "Describe a Python project.", evaluation_guidance: "Look for examples." }];
const framework = { competencies: [
  { name: "Python", description: "Programming", weight: 60 },
  { name: "SQL", description: "Data", weight: 40 },
] };
const context = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, competency_framework: framework };
const assessment = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, overall_score: null, coverage: 60,
  assessment_result: { competencies: [
    { competency_name: "Python", score: 80, rationale: "Relevant example", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] },
    { competency_name: "SQL", score: null, rationale: "Insufficient evidence", evidence: [], missing_evidence: ["A SQL example"] },
  ] } };

async function main() {
  const url = process.env.TEST_URL || "http://127.0.0.1:13000";
  const parsed = new URL(url);
  if (parsed.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(parsed.hostname) || parsed.username || parsed.password) {
    throw new Error("The browser test requires a local frontend URL.");
  }
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage();
  page.setDefaultTimeout(10000);
  let assessmentMode = "saved";
  let submitted = false;
  const calls = [];
  // Fail closed if the frontend is accidentally configured for another API.
  await page.route("**/*", route => {
    const request = route.request();
    if (new URL(request.url()).origin === parsed.origin &&
        !["fetch", "xhr"].includes(request.resourceType())) return route.continue();
    return route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    calls.push({ path, method, authorization: request.headers().authorization });
    let data, status = 200;
    if (path === `/public/requisitions/${LINK}`) data = { title: "Fictional Data Engineer", location: "Dubai", questions: [{ question_id: 1, question: questions[0].question }] };
    else if (path === `/public/requisitions/${LINK}/applications` && method === "POST") { submitted = true; data = { status: "received" }; status = 202; }
    else if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Fictional Data Engineer", location: "Dubai", status: "Active", competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER, screening_questionnaire: { questions }, screening_revision: 1, screening_competency_revision: 1, screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) data = { detail: "No link" }, status = 404;
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) data = { applications: submitted ? [{ id: APP, job_id: JOB, candidate_name: "Demo Candidate", candidate_email: "demo@example.test", status: "Applied", submitted_at: "2026-12-23T10:00:00Z", answers: [{ question_id: 1, answer: "Built a fictional report." }] }] : [], has_more: false };
    else if (path.endsWith("/assessment-context")) data = context;
    else if (path.endsWith("/assessment")) {
      if (assessmentMode === "slow") await new Promise(resolve => setTimeout(resolve, 300));
      if (assessmentMode === "denied") { status = 403; data = { detail: "Denied" }; }
      else if (assessmentMode === "error") { status = 503; data = { detail: "Unavailable" }; }
      else if (assessmentMode === "complete") {
        const complete = structuredClone(assessment);
        complete.overall_score = 76; complete.coverage = 100;
        complete.assessment_result.competencies[1] = { competency_name: "SQL", score: 70, rationale: "Relevant SQL work", evidence: [{ source: "cv", question_id: null, quote: "Used SQL." }], missing_evidence: [] };
        data = { assessment: complete };
      }
      else data = { assessment: assessmentMode === "empty" ? null : assessment };
    } else { status = 404; data = { detail: "Unexpected mock request" }; }
    await route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) });
  });
  try {
    await page.goto(`${url}/apply?token=${LINK}`);
    await page.getByLabel("Full name").fill("Demo Candidate");
    await page.getByLabel("Email address", { exact: true }).fill("demo@example.test");
    await page.locator('input[type="file"]').setInputFiles({ name: "fictional.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nfictional fixture\n%%EOF") });
    await page.locator('textarea[name="answer_1"]').fill("Built a fictional report.");
    await page.locator('input[name="privacy_acknowledged"]').check();
    await page.getByRole("button", { name: "Submit application" }).click();
    await page.getByText("Application received").waitFor();
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(`${url}/workspace`);
    await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    await page.getByText("Demo Candidate").waitFor();
    assessmentMode = "slow";
    await page.getByRole("button", { name: "Load assessment" }).click();
    await page.getByRole("status").getByText("Loading assessment...").waitFor();
    await page.getByText("Evidence coverage: 60%").waitFor();
    for (const text of ["Python (60% weight)", "SQL (40% weight)", "Built a fictional report.", "A SQL example", "Overall score: Not available", "AI recommendations require recruiter review."]) {
      assert.ok(await page.getByText(text, { exact: false }).count(), `Missing ${text}`);
    }
    assessmentMode = "complete";
    await page.getByRole("button", { name: "Refresh assessment" }).click();
    await page.getByText("Overall score: 76 / 100").waitFor();
    await page.getByText("Evidence coverage: 100%").waitFor();
    assessmentMode = "empty";
    await page.getByRole("button", { name: "Refresh assessment" }).click();
    await page.getByText("No saved assessment is available for this application.").waitFor();
    assessmentMode = "error";
    await page.getByRole("button", { name: "Load assessment" }).click();
    await page.getByRole("alert").getByText("Could not load the assessment. Please try again.").waitFor();
    assessmentMode = "saved";
    await page.getByRole("button", { name: "Load assessment" }).click();
    await page.getByText("Evidence coverage: 60%").waitFor();
    assessmentMode = "denied";
    await page.getByRole("button", { name: "Refresh assessment" }).click();
    await page.getByText("Assessment access is unavailable.", { exact: false }).waitFor();
    assert.equal(await page.getByRole("heading", { name: "Assessment scorecard" }).count(), 0);
    assert.ok(calls.filter(c => c.path.endsWith("/assessment") || c.path.endsWith("/assessment-context")).every(c => c.authorization === "Bearer fictional-recruiter-token"));
    console.log("PASS mocked fictional application-to-scorecard browser workflow, empty, failure and access-denied states");
  } catch (error) {
    console.error("Browser URL:", page.url(), "Mocked request paths:", calls.map(c => `${c.method} ${c.path}`));
    console.error("Page text:", (await page.locator("body").innerText()).slice(0, 2000));
    throw error;
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
