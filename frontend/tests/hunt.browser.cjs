// Fictional browser workflow: every application and provider API is mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002";
const CANDIDATE = "10000000-0000-4000-8000-000000000003", OWNER = "10000000-0000-4000-8000-000000000004";
const APP = "10000000-0000-4000-8000-000000000005", ASSESSMENT = "10000000-0000-4000-8000-000000000006";
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }] };
const source = { source_url: "https://www.linkedin.com/in/fictional-person/", source_title: "Fictional Person - Engineer", source_provider: "serper" };
const assessment = { model_id: "fictional-mock-only", assessment_id: ASSESSMENT, application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1,
  overall_score: 80, coverage: 100, assessment_result: { competencies: [{ competency_name: "Python", score: 80, rationale: "Fictional", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] }] } };
async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let saved = false, stage = "Hunted", linked = null, revision = 0, failSearch = false, denyHistory = false, denyLinked = false, stageWrites = 0, listReads = 0;
  let huntAssessment = null, generationRequest = null, generationAttempts = 0, override = null, terminalMode = false, mismatchedAudit = false;
  let holdSearch = false, releaseSearch, releaseLinked, markSearchStarted, markLinkedStarted;
  const searchStarted = new Promise(resolve => { markSearchStarted = resolve; });
  const linkedStarted = new Promise(resolve => { markLinkedStarted = resolve; });
  const huntEvidence = "Built a fictional Python report.";
  const huntAssessmentFixture = { assessment_id: ASSESSMENT, candidate_id: CANDIDATE, job_id: JOB, competency_revision: 1, version: 1, generated_by: OWNER, generated_at: "2026-12-23T10:00:00Z", model_id: "fictional-mock-only", rubric_version: "v1", competency_framework: framework, evidence_source: "recruiter_submitted_unverified", evidence_text: huntEvidence, overall_score: 80, coverage: 100, assessment_result: { competencies: [{ competency_name: "Python", score: 80, rationale: "Fictional example", evidence: [{ source: "recruiter_submitted_unverified", question_id: null, quote: huntEvidence }], missing_evidence: [] }] } };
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
      if (holdSearch) await new Promise(resolve => { releaseSearch = resolve; markSearchStarted(); });
      await new Promise(resolve => setTimeout(resolve, 250));
      if (failSearch) { status = 503; data = { detail: "Unavailable" }; } else data = { results: [source], requested_limit: 25 };
    } else if (path === root + "/candidates" && req.method() === "POST") {
      assert.deepEqual(req.postDataJSON(), { source_url: source.source_url, source_title: source.source_title });
      data = { candidate: candidate(), created: !saved }; saved = true;
    } else if (path === root + "/candidates") { listReads++; data = { candidates: saved ? [candidate()] : [], has_more: false }; }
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
    } else if (path === root + `/candidates/${CANDIDATE}/assessment` && req.method() === "POST") {
      const body = req.postDataJSON(); assert.equal(body.evidence_text, huntEvidence); assert.equal(body.evidence_attested, true); assert.equal(body.not_search_snippet, true);
      if (terminalMode) { status = 409; data = { detail: "Assessment request failed before dispatch. Reload before starting a new attempt." }; }
      else { if (generationRequest) assert.equal(body.request_id, generationRequest); else generationRequest = body.request_id;
        if (++generationAttempts === 1) { status = 503; data = { detail: "Unconfirmed" }; } else { huntAssessment = { ...huntAssessmentFixture, assessment_id: body.request_id }; data = { assessment: huntAssessment }; } }
    } else if (path === root + `/candidates/${CANDIDATE}/assessment/history`) data = { assessments: [{ assessment_id: huntAssessment.assessment_id, version: 1, generated_at: "2026-12-23T10:00:00Z", generated_by: OWNER, model_id: "fixture", rubric_version: "v1", overall_score: 80, coverage: 100 }], has_more: false };
    else if (path === root + `/candidates/${CANDIDATE}/assessment`) data = { assessment: huntAssessment, overrides: override ? [{ competency_name: "Python", score: 70, event_id: 2 }] : [], events: override ? [{ id: 2, assessment_id: huntAssessment.assessment_id, competency_name: "Python", previous_value: 80, updated_value: mismatchedAudit ? 71 : 70, reason: "Reviewed fictional evidence", actor_id: OWNER, created_at: "2026-12-23T10:00:00Z" }] : [], has_more: false, is_latest: Boolean(huntAssessment), adjusted_overall_score: huntAssessment ? (override ? 70 : 80) : null, adjusted_coverage: huntAssessment ? 100 : null };
    else if (path === root + `/candidates/${CANDIDATE}/score-override`) {
      const body = req.postDataJSON(); assert.deepEqual(body, { assessment_id: huntAssessment.assessment_id, competency_name: "Python", expected_score: 80, expected_event_id: null, new_score: 70, reason: "Reviewed fictional evidence" });
      override = true; data = { assessment_id: huntAssessment.assessment_id, competency_name: "Python", score: 70, event_id: 2 };
    } else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) data = { applications: [{ id: APP, job_id: JOB, candidate_name: "Fictional Applicant", candidate_email: "fixture@example.test", status: "Applied", answers: [{ question_id: 1, answer: "Built a fictional report." }] }], has_more: false };
    else if (path.endsWith(`/${APP}/assessment`)) { if (denyLinked === "held") { await new Promise(resolve => { releaseLinked = resolve; markLinkedStarted(); }); status = 403; data = { detail: "Denied" }; } else if (denyLinked) { status = 403; data = { detail: "Denied" }; } else data = { assessment }; }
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
    const readsBeforeFiltering = listReads;
    await page.setViewportSize({width:320,height:800});
    assert.equal(await hunt.getByLabel("Find saved profiles on this page").evaluate(element => { const r = element.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }), true);
    await page.setViewportSize({width:1280,height:720});
    await hunt.getByLabel("Find saved profiles on this page").fill("not a match");
    assert.equal(await page.evaluate(() => JSON.stringify(sessionStorage).includes("not a match") || JSON.stringify(localStorage).includes("not a match")), false);
    await hunt.getByRole("status").getByText("No matching profiles on this page.", {exact:false}).waitFor();
    assert.equal(await hunt.getByRole("group", {name:"Saved profile"}).count(), 0);
    await hunt.getByLabel("Find saved profiles on this page").fill("engineer");
    await hunt.getByLabel("HUNT stage").selectOption("Interview");
    await hunt.getByRole("status").getByText("Showing 0 of 1", {exact:false}).waitFor();
    await hunt.getByLabel("HUNT stage").selectOption("");
    assert.equal(await hunt.getByRole("group", {name:"Saved profile"}).locator("textarea").first().inputValue(), "Reviewed fictional profile");
    await hunt.getByRole("button", {name:"Clear HUNT filters"}).click();
    assert.equal(await hunt.getByLabel("Find saved profiles on this page").inputValue(), "");
    assert.equal(listReads, readsBeforeFiltering, "Filtering must not send candidate terms to the API.");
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
    await hunt.getByRole("button", { name: "Load assessment", exact: true }).click();
    await hunt.getByText("Overall score: 80 / 100").waitFor();
    const independent = hunt.getByRole("region", { name: "Independent HUNT assessment" });
    await independent.getByText("Candidate assessment generation is currently unavailable", {exact:false}).waitFor();
    await independent.getByLabel("Recruiter-supplied evidence").fill(huntEvidence);
    await independent.getByLabel("I attest this is separately supplied, job-relevant evidence for this candidate.").check();
    await independent.getByLabel("I confirm this evidence is not a search snippet or profile title.").check();
    await independent.getByRole("button", { name: "Generate HUNT assessment" }).click();
    await hunt.getByText("Candidate service is unavailable.", { exact: false }).waitFor();
    const savedRequest = await page.evaluate(() => Object.entries(sessionStorage).filter(([key]) => key.startsWith("assessment-attempt:v1:")));
    assert.equal(savedRequest.length, 1); assert.equal(savedRequest[0][1], generationRequest);
    assert.equal(JSON.stringify(savedRequest).includes(huntEvidence), false);
    assert.equal(JSON.stringify(savedRequest).includes("fictional-recruiter-token"), false);
    await page.reload(); await page.getByText("View requisition details").click();
    await hunt.getByRole("button", { name: "Load saved HUNT candidates" }).click();
    await independent.getByText("Re-enter the exact evidence supplied", { exact: false }).waitFor();
    await independent.getByLabel("Recruiter-supplied evidence").fill(huntEvidence);
    await independent.getByLabel("I attest this is separately supplied, job-relevant evidence for this candidate.").check();
    await independent.getByLabel("I confirm this evidence is not a search snippet or profile title.").check();
    await independent.getByRole("button", { name: "Retry HUNT assessment" }).click();
    await independent.getByText("FICTIONAL MOCK ASSESSMENT", { exact: false }).waitFor();
    await independent.getByText("Original overall score: 80 / 100", { exact: false }).waitFor();
    assert.equal(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith("assessment-attempt:v1:")).length), 0);
    terminalMode = true;
    await independent.getByLabel("Recruiter-supplied evidence").fill(huntEvidence);
    await independent.getByLabel("I attest this is separately supplied, job-relevant evidence for this candidate.").check();
    await independent.getByLabel("I confirm this evidence is not a search snippet or profile title.").check();
    await independent.getByRole("button", { name: "Generate HUNT assessment" }).click();
    await independent.getByText("The service confirmed this request failed before dispatch.", { exact: false }).waitFor();
    assert.equal(await independent.getByRole("button", { name: "Start a new HUNT assessment request" }).count(), 0);
    await independent.getByRole("button", { name: "Load HUNT assessment", exact: true }).click();
    await independent.getByLabel("I checked the latest HUNT assessment before starting a new request.").check();
    await independent.getByRole("button", { name: "Start a new HUNT assessment request" }).click();
    assert.equal(await independent.getByLabel("Recruiter-supplied evidence").isDisabled(), false);
    await independent.getByText("Recruiter-supplied, unverified:", { exact: false }).waitFor();
    await independent.getByLabel("Competency to override").selectOption("Python");
    await independent.getByLabel("Override score").fill("70");
    await independent.getByLabel("Override reason").fill("Reviewed fictional evidence");
    await independent.getByRole("button", { name: "Save HUNT score override" }).click();
    await independent.getByText("Recruiter-adjusted overall score: 70 / 100", { exact: false }).waitFor();
    await independent.getByText("Original overall score: 80 / 100", { exact: false }).waitFor();
    await independent.getByText(`Recruiter override: 70 / 100. Reason: Reviewed fictional evidence. Recruiter: ${OWNER}`, { exact: false }).waitFor();
    mismatchedAudit = true; await independent.getByRole("button", {name:"Load HUNT assessment", exact:true}).click();
    await independent.getByText("The assessment or request changed", {exact:false}).waitFor();
    assert.equal(await independent.getByText("Recruiter override: 70 / 100", {exact:false}).count(),0);
    mismatchedAudit = false; await independent.getByRole("button", {name:"Load HUNT assessment", exact:true}).click();
    await independent.getByText("Recruiter override: 70 / 100", {exact:false}).waitFor();
    await independent.getByRole("button", { name: "Load HUNT assessment versions" }).click();
    await independent.getByRole("button", { name: new RegExp(huntAssessment.assessment_id) }).click();
    await independent.getByText("Historical assessment view.", { exact: false }).waitFor();
    assert.equal(await independent.getByRole("button", { name: "Save HUNT score override" }).count(), 0);
    await hunt.getByRole("button", { name: "Load assessment", exact: true }).click();
    await hunt.getByText("Overall score: 80 / 100").waitFor();
    await hunt.getByLabel("Job title").fill("Data Engineer"); await hunt.getByLabel("Maximum results").selectOption("25");
    denyLinked = "held"; await hunt.getByRole("button", { name: "Refresh assessment" }).click(); await linkedStarted;
    holdSearch = true; await hunt.getByRole("button", { name: "Search profiles" }).click(); await searchStarted; releaseLinked();
    await hunt.getByRole("alert").filter({ hasText: "Candidate access is unavailable" }).waitFor();
    holdSearch = false; releaseSearch(); await page.waitForTimeout(400);
    assert.equal(await independent.count(), 0);
    assert.equal(await hunt.getByRole("heading", { name: "Search results" }).count(), 0);
    denyLinked = false;
    await page.reload({ waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByText("View requisition details").click();
    await hunt.getByRole("button", { name: "Load saved HUNT candidates" }).click();
    await hunt.getByText("Stage: Under Review", { exact: false }).waitFor();
    await hunt.getByLabel("Job title").fill("Data Engineer"); await hunt.getByLabel("Maximum results").selectOption("25");
    failSearch = true; await hunt.getByRole("button", { name: "Search profiles" }).click();
    await hunt.getByRole("alert").filter({ hasText: "Candidate service is unavailable" }).waitFor();
    failSearch = false;
    await hunt.getByRole("button", { name: "Load saved HUNT candidates" }).click();
    await hunt.getByRole("button", { name: "Search profiles" }).click();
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
