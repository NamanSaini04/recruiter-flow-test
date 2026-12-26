// Browser integration test with entirely fictional fixtures and mocked HTTP APIs.
// Run with Playwright available to Node and the frontend dev server at TEST_URL.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { demoLeadership: demoResult } = require("./psychometricFixture.cjs");

const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const LINK = "10000000-0000-4000-8000-000000000004";
const OWNER = "10000000-0000-4000-8000-000000000005";
const ASSESSMENT = "10000000-0000-4000-8000-000000000006";
const APP2 = "10000000-0000-4000-8000-000000000007";
const PSY_ID = "10000000-0000-4000-8000-000000000008", PSY_TEMPLATE = "10000000-0000-4000-8000-000000000009";
const demoAssignment = {id:PSY_ID,status:"completed",candidate_kind:"apply",candidate_id:APP,template_id:PSY_TEMPLATE,template_version:1,template_kind:"leadership",layer:"foundation",response_version:1,link_revision:0,source_kind:"fictional_demo",source_version:"fictional-demo-v1",latest_result:demoResult};
const questions = [{ competency_name: "Python", question: "Describe a Python project.", evaluation_guidance: "Look for examples." }];
const framework = { competencies: [
  { name: "Python", description: "Programming", weight: 60 },
  { name: "SQL", description: "Data", weight: 40 },
] };
const context = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, competency_framework: framework, screening_questionnaire: {questions} };
const assessment = { model_id: "fictional-mock-only", assessment_id: ASSESSMENT, application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, overall_score: null, coverage: 60,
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
  let generationRequest = null, generationAttempts = 0, terminalMode = false, addSecond = false, gatedMode = false, gatedCount = 0, releaseFirst, releaseSecond;
  let holdList = false, releaseList, releaseDenied, markListStarted, markDeniedStarted;
  const listStarted = new Promise(resolve => { markListStarted = resolve; });
  const deniedStarted = new Promise(resolve => { markDeniedStarted = resolve; });
  let markFirstStarted, markSecondStarted;
  const firstStarted = new Promise(resolve => { markFirstStarted = resolve; });
  const secondStarted = new Promise(resolve => { markSecondStarted = resolve; });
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
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) {
      if (holdList) await new Promise(resolve => { releaseList = resolve; markListStarted(); });
      const first = { id: APP, job_id: JOB, candidate_name: "Demo Candidate", candidate_email: "demo@example.test", status: "Applied", submitted_at: "2026-12-23T10:00:00Z", current_salary:"0.00", expected_salary:"12500.50", salary_currency:"AED", salary_period:"monthly", notice_period_days:30, answers: [{ question_id: 1, answer: "Built a fictional report." }] };
      data = { applications: submitted ? [first, ...(addSecond ? [{ ...first, id: APP2, candidate_name: "Another Candidate", candidate_email: "another@example.test" }] : [])] : [], has_more: false };
    }
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/psychometric/assignments`) { assert.equal(new URL(request.url()).searchParams.get("candidate_id"),APP); data = { assignments:[demoAssignment] }; }
    else if (path.endsWith(`/${APP2}/review`)) { status = 403; data = { detail: "Denied" }; }
    else if (path.endsWith("/review")) data = { application_id: APP, job_id: JOB, stage: "Applied", assessment_id: null, adjusted_overall_score: null, adjusted_coverage: null, overrides: [], events: [], has_more: false };
    else if (path.endsWith("/assessment-context")) data = context;
    else if (path.endsWith("/assessment/generate")) {
      const body = request.postDataJSON();
      assert.deepEqual(Object.keys(body), ["request_id"], "Candidate terms must not be included in the assessment generation request.");
      if (gatedMode) {
        const first = ++gatedCount === 1;
        await new Promise(resolve => { if (first) { releaseFirst = resolve; markFirstStarted(); } else { releaseSecond = resolve; markSecondStarted(); } });
        status = 503; data = { detail: "Unconfirmed" };
      }
      else if (terminalMode) { status = 409; data = { detail: "Assessment request failed before dispatch. Reload before starting a new attempt." }; }
      else { if (generationRequest) assert.equal(body.request_id, generationRequest); else generationRequest = body.request_id;
        if (++generationAttempts === 1) { status = 503; data = { detail: "Unconfirmed" }; } else { assessment.assessment_id = body.request_id; data = { assessment }; } }
    }
    else if (path.endsWith("/assessment/history")) data = { assessments: [{ assessment_id: assessment.assessment_id, generated_at: "2026-12-23T10:00:00Z", generated_by: OWNER, model_id: "fixture", rubric_version: "v1", overall_score: null, coverage: 60 }], has_more: false };
    else if (path.endsWith(`/assessment/versions/${assessment.assessment_id}`)) data = { assessment };
    else if (path.endsWith("/assessment")) {
      if (assessmentMode === "slow") await new Promise(resolve => setTimeout(resolve, 300));
      if (assessmentMode === "denied-held") { await new Promise(resolve => { releaseDenied = resolve; markDeniedStarted(); }); status = 403; data = { detail: "Denied" }; }
      else if (assessmentMode === "denied") { status = 403; data = { detail: "Denied" }; }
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
    await page.getByText("Candidate assessment generation is currently unavailable", {exact:false}).waitFor();
    assessmentMode = "slow";
    await page.getByRole("button", { name: "Load assessment", exact: true }).click();
    await page.getByRole("status").getByText("Loading assessment...").waitFor();
    await page.getByText("Evidence coverage: 60%").waitFor();
    await page.getByText("Captured question: Describe a Python project.").waitFor();
    await page.getByText("Captured screening questionnaire revision: 1.").waitFor();
    await page.getByText("FICTIONAL MOCK ASSESSMENT", { exact: false }).first().waitFor();
    const candidateCard = page.getByRole("group", {name:"Demo Candidate"});
    const psych = candidateCard.getByRole("region", {name:"Psychometric assessments"});
    await psych.getByRole("button",{name:"Load psychometric assessments"}).click();
    await psych.getByText("Fictional demonstration only; not validated; not for hiring.").waitFor();
    await psych.getByText("Core index: 66.67", {exact:false}).waitFor();
    assert.equal(await candidateCard.getByText("Score: 80 / 100", {exact:true}).count(),1);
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
    await page.getByRole("button", { name: "Load assessment", exact: true }).click();
    await page.getByRole("alert").getByText("Could not load the assessment. Please try again.").waitFor();
    assessmentMode = "saved";
    await page.getByRole("button", { name: "Load assessment", exact: true }).click();
    await page.getByText("Evidence coverage: 60%").waitFor();
    await page.getByRole("button", { name: "Load or refresh review" }).click();
    await page.getByText("Current stage: Applied").waitFor();
    await page.getByRole("button", { name: "Generate assessment", exact: true }).click();
    await page.getByText("Assessment generation could not be confirmed", { exact: false }).waitFor();
    assert.equal(await page.getByText("Current stage: Applied").count(), 0);
    const storedBeforeReload = await page.evaluate(() => Object.entries(sessionStorage).filter(([key]) => key.startsWith("assessment-attempt:v1:")));
    assert.equal(storedBeforeReload.length, 1); assert.equal(storedBeforeReload[0][1], generationRequest);
    assert.equal(JSON.stringify(storedBeforeReload).includes("fictional-recruiter-token"), false);
    await page.reload(); await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click(); await page.getByText("Demo Candidate").waitFor();
    await page.getByText("A request ID is saved for this recruiter and application", { exact: false }).waitFor();
    await page.getByRole("button", { name: "Generate assessment", exact: true }).click();
    await page.getByText("Evidence coverage: 60%").waitFor();
    assert.equal(generationAttempts, 2);
    assert.equal(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith("assessment-attempt:v1:")).length), 0);
    terminalMode = true;
    await page.getByRole("button", { name: "Generate assessment", exact: true }).click();
    await page.getByText("The service confirmed this request failed before dispatch.", { exact: false }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Start a new assessment request" }).count(), 0);
    await page.getByRole("button", { name: "Load assessment", exact: true }).click();
    await page.getByLabel("I checked the latest assessment before starting a new request.").check();
    await page.getByRole("button", { name: "Start a new assessment request" }).click();
    await page.getByRole("button", { name: "Load assessment versions" }).click();
    await page.getByRole("button", { name: new RegExp(assessment.assessment_id) }).click();
    await page.getByText("Historical assessment view.", { exact: false }).waitFor();
    assessmentMode = "denied-held";
    await page.getByRole("button", { name: "Refresh assessment" }).click();
    await deniedStarted; holdList = true; await page.getByRole("button", { name: "Refresh applicants" }).click(); await listStarted;
    releaseDenied();
    await page.locator(`#applications-${JOB}`).getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    holdList = false; releaseList(); await page.waitForTimeout(250);
    assert.equal(await page.getByRole("heading", { name: "Assessment scorecard" }).count(), 0);
    assert.equal(await page.getByText("Demo Candidate", { exact: true }).count(), 0);
    assert.ok(calls.filter(c => c.path.endsWith("/assessment") || c.path.endsWith("/assessment-context")).every(c => c.authorization === "Bearer fictional-recruiter-token"));
    assessmentMode = "saved"; addSecond = true; gatedMode = true;
    // The shared access epoch intentionally blocks the denied view until reload.
    await page.reload({ waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    const first = page.getByRole("group", { name: "Demo Candidate" });
    const second = page.getByRole("group", { name: "Another Candidate" });
    await second.waitFor();
    await first.getByRole("button", { name: "Generate assessment", exact: true }).click();
    await first.getByText("Generating assessment for this application...").waitFor();
    await firstStarted;
    assert.equal(await page.getByRole("button", { name: "Refresh applicants" }).isDisabled(), true);
    await second.getByRole("button", { name: "Load or refresh review" }).click();
    await page.locator(`#applications-${JOB}`).getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    await page.reload({ waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    await first.waitFor();
    await first.getByRole("button", { name: "Generate assessment", exact: true }).click();
    await first.getByText("Generating assessment for this application...").waitFor();
    await secondStarted;
    releaseFirst();
    await page.waitForTimeout(250);
    assert.equal(await first.getByRole("button", { name: "Load or refresh review" }).isDisabled(), true);
    releaseSecond();
    await first.getByText("Assessment generation could not be confirmed", { exact: false }).waitFor();
    assert.equal(await first.getByRole("button", { name: "Load or refresh review" }).isDisabled(), false);
    await page.addInitScript(() => {
      const original = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) { if (String(key).startsWith("assessment-attempt:v1:")) throw new DOMException("Blocked", "SecurityError"); return original.call(this, key, value); };
    });
    await page.reload(); await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    const blocked = page.getByRole("group", { name: "Demo Candidate" });
    await blocked.getByText("Assessment request recovery is unavailable.", { exact: false }).waitFor();
    assert.equal(await blocked.getByRole("button", { name: "Generate assessment", exact: true }).isDisabled(), true);
    console.log("PASS mocked fictional application-to-scorecard browser workflow, empty, failure and access-denied states");
  } catch (error) {
    console.error("Browser URL:", page.url(), "Mocked request paths:", calls.map(c => `${c.method} ${c.path}`));
    console.error("Page text:", (await page.locator("body").innerText()).slice(0, 2000));
    throw error;
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
