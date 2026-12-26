// Fictional browser integration: all API responses are local mocks.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const ASSESSMENT = "10000000-0000-4000-8000-000000000004";
const OWNER = "10000000-0000-4000-8000-000000000005";
const root = `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}`;
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }] };
const assessment = { model_id: "fictional-mock-only", assessment_id: ASSESSMENT, application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1,
  overall_score: 80, coverage: 100, assessment_result: { competencies: [
    { competency_name: "Python", score: 80, rationale: "Relevant work", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] },
  ] } };
async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let stage = "Applied", events = [], overrides = [], conflict = false, denied = false, mismatch = false, missingEvent = false, writes = 0;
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
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) data = { applications: [{ id: APP, job_id: JOB, candidate_name: "Fictional Candidate", candidate_email: "candidate@example.test", status: stage, submitted_at: "2026-12-23T10:00:00Z", answers: [{ question_id: 1, answer: "Built a fictional report." }] }], has_more: false };
    else if (path === root + "/assessment") data = { assessment };
    else if (path === root + "/assessment-context") data = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, competency_framework: framework };
    else if (path === root + "/review") {
      if (denied) { status = denied === true ? 403 : denied; data = { detail: "Denied" }; }
      else data = { application_id: APP, job_id: JOB, stage, assessment_id: ASSESSMENT, overrides, events: missingEvent ? [] : mismatch ? events.map(e => e.action === "score_override" ? {...e, updated_value:74} : e) : events, has_more: false,
        adjusted_overall_score: overrides.length ? 75 : 80, adjusted_coverage: 100 };
    }
    else if (path === root + "/stage") {
      writes++; const body = req.postDataJSON();
      assert.equal(body.expected_stage, stage); assert.equal(body.new_stage, "Screening"); assert.equal(body.reason, "Reviewed application");
      stage = body.new_stage;
      events.unshift({ id: 1, action: "stage", assessment_id: null, competency_name: null, previous_value: "Applied", updated_value: stage, reason: body.reason, actor_id: OWNER, created_at: "2026-12-23T10:00:00Z" });
      data = { stage, event_id: 1 };
    } else if (path === root + "/score-override") {
      writes++; const body = req.postDataJSON();
      if (conflict) { status = 409; data = { detail: "Changed" }; }
      else {
        assert.deepEqual(body, { assessment_id: ASSESSMENT, competency_name: "Python", expected_score: 80, expected_event_id: null, new_score: 75, reason: "Reviewed evidence" });
        overrides = [{ competency_name: "Python", score: 75, event_id: 2 }];
        events.unshift({ id: 2, action: "score_override", assessment_id: ASSESSMENT, competency_name: "Python", previous_value: 80, updated_value: 75, reason: body.reason, actor_id: OWNER, created_at: "2026-12-23T10:01:00Z" });
        data = { assessment_id: ASSESSMENT, competency_name: "Python", score: 75, event_id: 2 };
      }
    } else { status = 404; data = {}; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) });
  });
  try {
    await page.goto(url.href);
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href);
    await page.getByText("View requisition details").click();
    await page.getByRole("button", { name: "Load applicants" }).click();
    await page.getByText("Fictional Candidate", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Load or refresh review" }).click();
    await page.getByText("Current stage: Applied").waitFor();
    await page.getByLabel("Next stage").selectOption("Screening");
    await page.getByRole("button", { name: "Save stage change" }).click();
    assert.equal(writes, 0);
    await page.getByLabel("Stage change reason").fill("Reviewed application");
    await page.getByRole("button", { name: "Save stage change" }).click();
    await page.getByText("Current stage: Screening").waitFor();
    await page.getByLabel("Competency").selectOption("Python");
    await page.getByText("Original AI score: 80.", { exact: false }).waitFor();
    await page.getByLabel("Manual score (0–100)").fill("75");
    await page.getByLabel("Override reason").fill("Reviewed evidence");
    await page.getByRole("button", { name: "Save score override" }).click();
    await page.getByText("Python: 75 / 100").waitFor();
    await page.getByText("Recruiter-adjusted overall score: 75 / 100").waitFor();
    const manual = page.getByRole("region", {name:"Current manual scores"});
    await manual.getByText("Original AI score: 80 / 100", { exact: false }).waitFor();
    await manual.getByText("Reason: Reviewed evidence.", { exact: false }).waitFor();
    await manual.getByText(`Recruiter: ${OWNER}`, { exact: false }).waitFor();
    missingEvent = true; await page.getByRole("button", { name: "Load or refresh review" }).click();
    await manual.getByText("Audit event 2 is not on this history page", { exact: false }).waitFor();
    mismatch = true; missingEvent = false; await page.getByRole("button", { name: "Load or refresh review" }).click();
    await page.getByText("The application or assessment changed.", {exact:false}).waitFor();
    assert.equal(await manual.count(),0);
    mismatch = false; await page.getByRole("button", { name: "Load or refresh review" }).click();
    await manual.getByText("Reason: Reviewed evidence.", {exact:false}).waitFor();
    assert.equal(assessment.assessment_result.competencies[0].score, 80);
    assert.equal(assessment.assessment_result.competencies[0].evidence[0].quote, "Built a fictional report.");
    await page.getByRole("button", { name: "Load assessment", exact: true }).click();
    await page.getByText("Screening question 1: “Built a fictional report.”").waitFor();
    conflict = true;
    await page.getByLabel("Manual score (0–100)").fill("60");
    await page.getByLabel("Override reason").fill("Another review");
    await page.getByRole("button", { name: "Save score override" }).click();
    await page.getByText("The application or assessment changed.", { exact: false }).waitFor();
    denied = true;
    await page.getByRole("button", { name: "Load or refresh review" }).click();
    await page.locator(`#applications-${JOB}`).getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    assert.equal(await page.getByText("Fictional Candidate", { exact: true }).count(), 0);
    denied=false;await page.reload({waitUntil:"domcontentloaded"});await page.getByText("View requisition details").click();await page.getByRole("button",{name:"Load applicants"}).click();
    await page.evaluate(()=>{const original=Storage.prototype.removeItem;Storage.prototype.removeItem=function(key){if(key==="session")throw new DOMException("Blocked","SecurityError");return original.call(this,key);};});
    denied=401;await page.getByRole("button",{name:"Load or refresh review"}).click();
    await page.locator(`#applications-${JOB}`).getByText("Candidate access is unavailable.",{exact:false}).waitFor();
    assert.equal(await page.getByText("Fictional Candidate",{exact:true}).count(),0);
    console.log("PASS mocked fictional stage, reason, score override, audit, conflict and denied-access workflow");
  } catch (error) { console.error((await page.locator("body").innerText()).slice(0, 2000)); throw error; }
  finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
