// Fictional browser regression; every API response is intercepted and mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const OWNER = "10000000-0000-4000-8000-000000000004";
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = question => ({ questions: [{ competency_name: "Python", question, evaluation_guidance: "Look for an example." }] });
const applicant = { id: APP, job_id: JOB, candidate_name: "Fictional Applicant", candidate_email: "fictional@example.test", status: "Applied",
  mobile_number: "+971 50 123 4567", current_location: "Fictional City", linkedin_url: "https://www.linkedin.com/in/fictional-engineer/", work_status: "Available to work",
  current_salary: "0.00", expected_salary: "12500.50", salary_currency: "AED", salary_period: "monthly", notice_period_days: 0,
  submitted_at: "2026-12-23T10:00:00Z", screening_revision: 3, answers: [{ question_id: 1, answer: "Built a fictional report." }] };
const captured = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 3,
  competency_framework: framework, screening_questionnaire: questionnaire("Captured original question?"), captured_at: "2026-12-23T10:00:00Z" };

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let mode = "valid", cvMode = "valid", count = 0, listReads = 0, paging = false, markHeld, releaseHeld, markDeniedHeld, releaseDeniedHeld, markCloseDenied, releaseCloseDenied, holdList = false, markListHeld, releaseList;
  const held = new Promise(resolve => { markHeld = resolve; });
  const deniedHeld = new Promise(resolve => { markDeniedHeld = resolve; });
  const closeDenied = new Promise(resolve => { markCloseDenied = resolve; });
  const listHeld = new Promise(resolve => { markListHeld = resolve; });
  // Model a response that arrives despite cancellation so stale successes and
  // observed same-scope authorization errors are tested independently.
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = (input, options) => typeof input === "string" && input.endsWith("/assessment-context")
      ? original(input, { ...options, signal: undefined }) : original(input, options);
  });
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    if (path === `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}/cv`)
      return cvMode === "changed" ? route.fulfill({status:409,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify({detail:"Changed"})}) : route.fulfill({ status: 200, contentType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers: {"access-control-allow-origin": "*"}, body: "fictional DOCX response" });
    let data, status = 200;
    if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Fictional Engineer", location: "Fictional location", status: "Active",
      competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER,
      screening_questionnaire: questionnaire("Different current question?"), screening_revision: 4, screening_competency_revision: 1,
      screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) { status = 404; data = {}; }
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) {
      listReads++;
      if (holdList) { holdList = false; markListHeld(); await new Promise(resolve => { releaseList = resolve; }); }
      const offset = Number(new URL(req.url()).searchParams.get("offset") || "0");
      data = paging && offset === 25
        ? {applications:[{...applicant,id:"10000000-0000-4000-8000-000000000005",candidate_name:"Second Fictional Applicant",candidate_email:"second@example.test"}],has_more:false}
        : { applications: [applicant], has_more: paging };
    }
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}/assessment-context`) {
      count++;
      if (mode === "held") { markHeld(); await new Promise(resolve => { releaseHeld = resolve; }); }
      if (mode === "held-denied-aba") { markDeniedHeld(); await new Promise(resolve => { releaseDeniedHeld = resolve; }); status = 403; data = { detail: "Denied" }; }
      else if (mode === "held-denied-close") { markCloseDenied(); await new Promise(resolve => { releaseCloseDenied = resolve; }); status = 403; data = { detail: "Denied" }; }
      else if (mode === "missing") { status = 409; data = { detail: "Unavailable" }; }
      else if (mode === "denied") { status = 403; data = { detail: "Denied" }; }
      else data = mode === "mismatch" ? { ...captured, screening_revision: 4 } : captured;
    } else { status = 404; data = {}; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) }).catch(() => {});
  });
  try {
    await page.goto(url.href);
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href);
    await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    const card = page.getByRole("group", { name: "Fictional Applicant" });
    await card.getByText("Mobile number: +971 50 123 4567").waitFor();
    await card.getByText("Current location: Fictional City").waitFor();
    await card.getByText("Work status: Available to work").waitFor();
    assert.equal(await card.getByRole("link", { name: "View profile" }).getAttribute("href"), "https://www.linkedin.com/in/fictional-engineer/");
    assert.equal(await card.getByRole("link", { name: "View profile" }).getAttribute("rel"), "noopener noreferrer");
    await card.getByText("Current salary: AED 0.00 (monthly)").waitFor();
    await card.getByText("Expected salary: AED 12500.50 (monthly)").waitFor();
    await card.getByText("Notice period: 0 days").waitFor();
    const [download] = await Promise.all([page.waitForEvent("download"), card.getByRole("button", {name:"Download CV"}).click()]);
    assert.equal(download.suggestedFilename(), "candidate-cv.docx");
    cvMode="changed";await card.getByRole("button",{name:"Download CV"}).click();
    await page.getByRole("region",{name:"Candidate applications"}).getByRole("alert").getByText("The application, CV or requisition changed.",{exact:false}).waitFor();
    assert.equal(await card.getByText("Fictional Applicant",{exact:true}).count(),1);cvMode="valid";
    const details = card.locator("details").filter({ hasText: "View screening answers" });
    await details.locator("summary").click();
    await details.getByText("Captured original question?").waitFor();
    assert.equal(await details.getByText("Different current question?").count(), 0);
    assert.equal(await details.getByText("Built a fictional report.").count(), 1);

    const applications = page.getByRole("region", {name:"Candidate applications"});
    const readsBeforeFiltering = listReads;
    await page.setViewportSize({width:320,height:800});
    assert.equal(await applications.getByLabel("Find applicants on this page").evaluate(element => { const r = element.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }), true);
    await page.setViewportSize({width:1280,height:720});
    await applications.getByLabel("Find applicants on this page").fill("not a match");
    assert.equal(await page.evaluate(() => JSON.stringify(sessionStorage).includes("not a match") || JSON.stringify(localStorage).includes("not a match")), false);
    await applications.getByRole("status").getByText("No matching applicants on this page.", {exact:false}).waitFor();
    assert.equal(await page.getByRole("group", {name:"Fictional Applicant"}).count(), 0);
    await applications.getByLabel("Find applicants on this page").fill("fictional@example");
    await applications.getByLabel("Applicant stage").selectOption("Interview");
    await applications.getByRole("status").getByText("Showing 0 of 1", {exact:false}).waitFor();
    await applications.getByLabel("Applicant stage").selectOption("");
    await card.getByText("Captured original question?").waitFor();
    assert.equal(await details.getAttribute("open"), "");
    await applications.getByRole("button", {name:"Clear applicant filters"}).click();
    assert.equal(await applications.getByLabel("Find applicants on this page").inputValue(), "");
    assert.equal(listReads, readsBeforeFiltering, "Filtering must not send candidate terms to the API.");

    paging = true;
    await applications.getByRole("button", {name:"Refresh applicants"}).click();
    await applications.getByRole("button", {name:"Next", exact:true}).waitFor({state:"visible"});
    await applications.getByLabel("Find applicants on this page").fill("fictional@example.test");
    await applications.getByRole("button", {name:"Next", exact:true}).click();
    await applications.getByRole("status").getByText("No matching applicants on this page.", {exact:false}).waitFor();
    assert.equal(await applications.getByLabel("Find applicants on this page").inputValue(), "fictional@example.test");
    await applications.getByRole("button", {name:"Clear applicant filters"}).click();
    await applications.getByRole("group", {name:"Second Fictional Applicant"}).waitFor();
    paging = false;
    await applications.getByRole("button", {name:"Previous", exact:true}).click();
    await applications.getByRole("group", {name:"Fictional Applicant"}).waitFor();
    await details.locator("summary").click();
    await details.getByText("Captured original question?").waitFor();

    await details.locator("summary").click(); mode = "missing";
    await details.locator("summary").click();
    await details.getByText("Captured screening questions are unavailable.", { exact: false }).waitFor();
    assert.equal(await details.getByText("Question 1", { exact: true }).count(), 1);
    assert.equal(await details.getByText("Captured original question?").count(), 0);
    mode = "mismatch"; await details.getByRole("button", { name: "Retry captured questions" }).click();
    await details.getByText("Captured screening questions are unavailable.", { exact: false }).waitFor();
    assert.equal(await details.getByText("Different current question?").count(), 0);
    mode = "valid"; await details.getByRole("button", { name: "Retry captured questions" }).click();
    await details.getByText("Captured original question?").waitFor();

    await details.locator("summary").click(); mode = "held";
    await details.locator("summary").click(); await held;
    await details.locator("summary").click(); mode = "valid"; releaseHeld();
    await details.locator("summary").click();
    await details.getByText("Captured original question?").waitFor();
    assert.ok(count >= 5);

    // A refreshed applicant with the same ID but another submitted revision
    // must not inherit labels from the previous snapshot.
    applicant.screening_revision = 5; captured.screening_revision = 5;
    captured.screening_questionnaire = questionnaire("New captured question?");
    await page.getByRole("button", { name: "Refresh applicants" }).click();
    await details.getByRole("button", { name: "Load captured questions" }).waitFor();
    assert.equal(await details.getByText("Captured original question?").count(), 0);
    await details.getByRole("button", { name: "Load captured questions" }).click();
    await details.getByText("New captured question?").waitFor();

    // An open details panel returns to an explicit retry after the parent is
    // temporarily disabled during a slow refresh.
    holdList = true;
    await page.getByRole("button", { name: "Refresh applicants" }).click(); await listHeld;
    await details.getByText("Screening answers are temporarily unavailable.").waitFor();
    assert.equal(await details.getByText("New captured question?").count(), 0);
    releaseList();
    await details.getByRole("button", { name: "Load captured questions" }).waitFor();
    await details.getByRole("button", { name: "Load captured questions" }).click();
    await details.getByText("New captured question?").waitFor();

    // A changed answer count with the same revision must not reuse a
    // previously validated question array.
    applicant.answers.push({ question_id: 2, answer: "Another fictional answer." });
    await page.getByRole("button", { name: "Refresh applicants" }).click();
    await details.getByRole("button", { name: "Load captured questions" }).waitFor();
    assert.equal(await details.getByText("New captured question?").count(), 0);
    await details.getByRole("button", { name: "Load captured questions" }).click();
    await details.getByText("Captured screening questions are unavailable.", { exact: false }).waitFor();
    assert.equal(await details.getByText("Question 2", { exact: true }).count(), 1);

    // An old denial from scope A must not clear the newer A after A→B→A.
    mode = "held-denied-aba";
    await details.getByRole("button", { name: "Retry captured questions" }).click(); await deniedHeld;
    applicant.screening_revision = 6;
    await page.getByRole("button", { name: "Refresh applicants" }).click();
    await details.getByRole("button", { name: "Load captured questions" }).waitFor();
    applicant.screening_revision = 5;
    await page.getByRole("button", { name: "Refresh applicants" }).click();
    await details.getByRole("button", { name: "Load captured questions" }).waitFor();
    const oldDenial = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/applications/${APP}/assessment-context`));
    releaseDeniedHeld(); await oldDenial; await page.waitForTimeout(100);
    assert.equal(await page.getByText("Fictional Applicant", { exact: true }).isVisible(), true);

    // A denial actually observed for the current scope still clears access
    // after the recruiter closes the details panel.
    mode = "held-denied-close";
    await details.getByRole("button", { name: "Load captured questions" }).click(); await closeDenied;
    await details.locator("summary").click(); releaseCloseDenied();
    await page.locator(`#applications-${JOB}`).getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    assert.equal(await page.getByText("Fictional Applicant", { exact: true }).count(), 0);
    console.log("PASS: fictional captured screening context, missing/mismatched context, stale response and access denial");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
