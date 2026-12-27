// Fictional data only. Every API call is intercepted; no provider is contacted.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { demoLeadership: demoResult } = require("./psychometricFixture.cjs");

const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002";
const HUNT = "10000000-0000-4000-8000-000000000003", OWNER = "10000000-0000-4000-8000-000000000004";
const APP = "10000000-0000-4000-8000-000000000005", APP2 = "10000000-0000-4000-8000-000000000006";
const APP3 = "10000000-0000-4000-8000-000000000007", APP4 = "10000000-0000-4000-8000-000000000008";
const AID = "10000000-0000-4000-8000-000000000009", HID = "10000000-0000-4000-8000-000000000010";
const PSY_ID = "10000000-0000-4000-8000-000000000011", PSY_TEMPLATE = "10000000-0000-4000-8000-000000000012";
const demoAssignment = {id:PSY_ID,status:"completed",candidate_kind:"apply",candidate_id:APP,template_id:PSY_TEMPLATE,template_version:1,template_kind:"leadership",layer:"foundation",response_version:1,link_revision:0,source_kind:"fictional_demo",source_version:"fictional-demo-v1",latest_result:demoResult};
const pendingAssignment = {...demoAssignment, id: "10000000-0000-4000-8000-000000000013", candidate_id: APP2, status: "pending", response_version: 0, latest_result: null};
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 50 }, { name: "Design", description: "System design", weight: 50 }] };
const radarFramework = { competencies: [{ name: "Python", description: "Programming", weight: 40 }, { name: "Design", description: "System design", weight: 35 }, { name: "Delivery", description: "Project delivery", weight: 25 }] };
const fiveFramework = {competencies:["Python", "Design", "Delivery", "Leadership", "Collaboration"].map(name => ({name, description:`Fictional ${name}`, weight:20}))};
const tenFramework = {competencies:["Python", "Design", "Delivery", "Leadership", "Collaboration", "Communication", "Planning", "Reasoning", "Adaptability", "Strategy"].map(name => ({name, description:`Fictional ${name}`, weight:10}))};
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }, { competency_name: "Design", question: "Describe a design.", evaluation_guidance: "Look for examples." }] };
const apply = id => ({ id, job_id: JOB, candidate_name: `Fictional Applicant ${id.slice(-1)}`, candidate_email: "fictional@example.test", status: "Applied", answers: [{ question_id: 1, answer: "Built a fictional report." }] });
const hunt = { id: HUNT, job_id: JOB, source_url: "https://www.linkedin.com/in/fictional-person/", source_title: "Unverified profile title", source_provider: "recruiter_submitted", status: "Hunted", linked_application_id: APP, link_revision: 1, created_by: OWNER, created_at: "2026-12-23T10:00:00Z" };
const applyAssessment = { model_id: "fictional-mock-only", assessment_id: AID, application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, overall_score: null, coverage: 50, assessment_result: { competencies: [
  { competency_name: "Python", score: 80, rationale: "Fictional example", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] },
  { competency_name: "Design", score: null, rationale: "No supporting design evidence", evidence: [], missing_evidence: ["Design example missing"] },
] } };
const radarAssessment = { ...applyAssessment, overall_score: 63, coverage: 100, assessment_result: { competencies: radarFramework.competencies.map((c, index) => ({ competency_name: c.name, score: [80, 60, 40][index], rationale: "Fictional example", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] })) } };
const fiveAssessment = {...applyAssessment, overall_score:60, coverage:100, assessment_result:{competencies:fiveFramework.competencies.map((c,index)=>({competency_name:c.name,score:[80,60,40,70,50][index],rationale:"Fictional example",evidence:[{source:"screening",question_id:1,quote:"Built a fictional report."}],missing_evidence:[]}))}};
const tenAssessment = {...applyAssessment,overall_score:60,coverage:100,assessment_result:{competencies:tenFramework.competencies.map((c,index)=>({competency_name:c.name,score:[80,60,40,70,50,40,60,80,30,90][index],rationale:"Fictional example",evidence:[{source:"screening",question_id:1,quote:"Built a fictional report."}],missing_evidence:[]}))}};
const radarIncomplete = { ...radarAssessment, overall_score: null, coverage: 75, assessment_result: { competencies: radarAssessment.assessment_result.competencies.map((c, i) => i === 2 ? {...c, score: null, evidence: [], missing_evidence: ["No delivery evidence"]} : c) } };
const huntEvidence = "Built a fictional Python service.";
const huntAssessment = { assessment_id: HID, candidate_id: HUNT, job_id: JOB, competency_revision: 1, version: 1, generated_by: OWNER, generated_at: "2026-12-23T10:00:00Z", model_id: "fictional", rubric_version: "v1", competency_framework: framework, evidence_source: "recruiter_submitted_unverified", evidence_text: huntEvidence, overall_score: null, coverage: 50, assessment_result: { competencies: [
  { competency_name: "Python", score: 0, rationale: "Fictional supplied evidence", evidence: [{ source: "recruiter_submitted_unverified", question_id: null, quote: huntEvidence }], missing_evidence: [] },
  { competency_name: "Design", score: null, rationale: "No supplied design evidence", evidence: [], missing_evidence: ["Additional design evidence needed"] },
] } };
const huntOverlay = { ...huntAssessment, competency_framework: radarFramework, overall_score: 31, coverage: 100, assessment_result: { competencies: radarFramework.competencies.map((c, index) => ({ competency_name: c.name, score: [0, 60, 40][index], rationale: "Fictional example", evidence: [{source:"recruiter_submitted_unverified",question_id:null,quote:huntEvidence}], missing_evidence: [] })) } };
const huntFive = {...huntAssessment,competency_framework:fiveFramework,overall_score:44,coverage:100,assessment_result:{competencies:fiveFramework.competencies.map((c,index)=>({competency_name:c.name,score:[0,60,40,70,50][index],rationale:"Fictional example",evidence:[{source:"recruiter_submitted_unverified",question_id:null,quote:huntEvidence}],missing_evidence:[]}))}};
const huntTen = {...huntAssessment,competency_framework:tenFramework,overall_score:52,coverage:100,assessment_result:{competencies:tenFramework.competencies.map((c,index)=>({competency_name:c.name,score:[0,60,40,70,50,40,60,80,30,90][index],rationale:"Fictional example",evidence:[{source:"recruiter_submitted_unverified",question_id:null,quote:huntEvidence}],missing_evidence:[]}))}};
const huntOverlayMissing = { ...huntOverlay, overall_score: null, coverage: 75, assessment_result: { competencies: huntOverlay.assessment_result.competencies.map((c, i) => i === 2 ? {...c, score:null, evidence:[], missing_evidence:["No delivery evidence"]} : c) } };

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let mode = "ok", psychUnavailable = false, psychError = false, releaseHeld, markHeld, held, releaseUpload, markUpload, uploadHeld;
  function prepareHold() { held = new Promise(resolve => { markHeld = resolve; }); }
  function prepareUpload() { uploadHeld = new Promise(resolve => { markUpload = resolve; }); }
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), parsed = new URL(req.url()), path = parsed.pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    assert.ok(["Bearer fictional-recruiter-token", "Bearer fictional-recruiter-token-2"].includes(req.headers().authorization));
    if (req.method() === "POST" && path === `/clients/${CLIENT}/jd-text`) {
      markUpload(); await new Promise(resolve => { releaseUpload = resolve; });
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify({text:""}) }).catch(() => {});
    }
    assert.equal(req.method(), "GET");
    let data, status = 200;
    const root = `/clients/${CLIENT}/jobs/${JOB}`;
    if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Data Engineer", location: "Dubai", status: "Active", competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER, screening_questionnaire: questionnaire, screening_revision: 1, screening_competency_revision: 1, screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) { data = {}; status = 404; }
    else if (path === root + "/applications") {
      const offset = Number(parsed.searchParams.get("offset"));
      data = offset === 0 ? { applications: [apply(APP)], has_more: true } : { applications: [apply(APP2), apply(APP3), apply(APP4)], has_more: false };
    } else if (path === root + "/hunt/candidates") data = Number(parsed.searchParams.get("offset")) === 0 ? { candidates: [hunt], has_more: true } : { candidates: [], has_more: false };
    else if (path === root + "/psychometric/assignments") { if (psychUnavailable) {status=503;data={detail:"Unavailable"};} else if (psychError) {status=500;data={detail:"Fictional failure"};} else {assert.equal(parsed.searchParams.get("candidate_kind"),"apply");const candidate = parsed.searchParams.get("candidate_id");data={assignments:candidate===APP?[demoAssignment]:candidate===APP2?[pendingAssignment]:[]};} }
    else if (path === root + `/applications/${APP}/review`) {
      if (mode === "unavailable") { status = 503; data = { detail: "Unavailable" }; }
      else if (mode === "changed") { status = 409; data = { detail: "Changed" }; }
      else { if (["held", "scope", "timeout", "disabled-denial", "scope-denial"].includes(mode)) { markHeld(); await new Promise(resolve => { releaseHeld = resolve; }); }
        if (["disabled-denial", "scope-denial"].includes(mode)) { status = 403; data = { detail: "Denied" }; }
        else {
          data = { application_id: APP, job_id: JOB, stage: "Applied", assessment_id: AID, adjusted_overall_score: null, adjusted_coverage: 50, overrides: [{ competency_name: "Python", score: 75, event_id: 1 }], events: [{id:1,action:"score_override",assessment_id:AID,competency_name:"Python",previous_value:80,updated_value:75,reason:"Fictional review rationale",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z"}], has_more: false };
          if (mode === "radar" || mode.startsWith("overlay")) { data.adjusted_overall_score = 61; data.adjusted_coverage = 100; }
          if (mode === "overlay-five") data.adjusted_overall_score = 59;
          if (mode === "overlay-ten") data.adjusted_overall_score = 59.5;
          if (mode === "radar-no-override") { data.adjusted_overall_score = 63; data.adjusted_coverage = 100; data.overrides = []; data.events = []; }
          if (mode === "radar-missing") { data.adjusted_coverage = 75; }
          if (mode === "radar-filled") {
            data.adjusted_overall_score = 51; data.adjusted_coverage = 100;
            data.overrides.push({ competency_name: "Delivery", score: 0, event_id: 2 });
            data.events.push({id:2,action:"score_override",assessment_id:AID,competency_name:"Delivery",previous_value:null,updated_value:0,reason:"Fictional manual review",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z"});
          }
          if (mode === "missing-original-override") {
            data.adjusted_overall_score = 37.5;
            data.adjusted_coverage = 100;
            data.overrides.push({ competency_name: "Design", score: 0, event_id: 2 });
            data.events.push({id:2,action:"score_override",assessment_id:AID,competency_name:"Design",previous_value:null,updated_value:0,reason:"Fictional manual review",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z"});
          }
        } }
    } else if ([APP2, APP3, APP4].some(id => path === root + `/applications/${id}/review`)) {
      const id = path.split("/").at(-2), assessmentId = mode === "overlay-four" && [APP2, APP3].includes(id) ? (id === APP2 ? "10000000-0000-4000-8000-000000000020" : "10000000-0000-4000-8000-000000000021") : null;
      data = { application_id: id, job_id: JOB, stage: "Applied", assessment_id: assessmentId, adjusted_overall_score: assessmentId ? 63 : null, adjusted_coverage: assessmentId ? 100 : null, overrides: [], events: [], has_more: false };
    } else if (path === root + `/applications/${APP}/assessment`) data = { assessment: mode === "overlay-ten" ? tenAssessment : mode === "overlay-five" ? fiveAssessment : (["radar", "radar-no-override"].includes(mode) || mode.startsWith("overlay")) ? radarAssessment : mode.startsWith("radar-") ? radarIncomplete : applyAssessment };
    else if ([APP2, APP3, APP4].some(id => path === root + `/applications/${id}/assessment`)) {
      const id = path.split("/").at(-2), assessmentId = mode === "overlay-four" && [APP2, APP3].includes(id) ? (id === APP2 ? "10000000-0000-4000-8000-000000000020" : "10000000-0000-4000-8000-000000000021") : null;
      data = { assessment: assessmentId ? {...radarAssessment, application_id:id, assessment_id:assessmentId} : null };
    }
    else if ([APP2, APP3].some(id => path === root + `/applications/${id}/assessment-context`) && mode === "overlay-four") {
      const id = path.split("/").at(-2); data = { application_id:id, job_id:JOB, competency_revision:1, screening_revision:1, competency_framework:radarFramework };
    }
    else if (path === root + `/applications/${APP}/assessment-context`) data = { application_id: APP, job_id: JOB, competency_revision: 1, screening_revision: 1, competency_framework: mode === "overlay-ten" ? tenFramework : mode === "overlay-five" ? fiveFramework : (mode.startsWith("radar") || mode.startsWith("overlay")) ? radarFramework : framework, screening_questionnaire: questionnaire };
    else if (path === root + `/hunt/candidates/${HUNT}/assessment`) {
      if (mode === "held") { status = 403; data = { detail: "Denied" }; }
      else data = mode.startsWith("overlay") ? { assessment: mode === "overlay-ten" ? huntTen : mode === "overlay-five" ? huntFive : mode === "overlay-missing" ? huntOverlayMissing : huntOverlay, overrides: [], events: [], has_more: false, is_latest: true, adjusted_overall_score: mode === "overlay-ten" ? 52 : mode === "overlay-five" ? 44 : mode === "overlay-missing" ? null : 31, adjusted_coverage: mode === "overlay-missing" ? 75 : 100 } : { assessment: huntAssessment, overrides: [], events: [], has_more: false, is_latest: true, adjusted_overall_score: null, adjusted_coverage: 50 };
    } else { status = 404; data = {}; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) }).catch(() => {});
  });
  try {
    await page.goto(url.href, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByText("View requisition details").click();
    const compare = page.getByRole("region", { name: "Candidate comparison" });
    async function reloadFour() {
      await compare.getByRole("button", { name: "Load APPLY applications" }).click();
      await compare.getByLabel("Fictional Applicant 5").check();
      await compare.getByRole("button", { name: "More APPLY applications" }).click();
      await compare.getByLabel("Fictional Applicant 6").check();
      await compare.getByLabel("Fictional Applicant 7").check();
      await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
      await compare.getByLabel("Unverified profile title (unverified profile title)").check();
    }
    await compare.getByRole("button", { name: "Load APPLY applications" }).click();
    await compare.getByLabel("Fictional Applicant 5").check();
    await compare.getByRole("button", { name: "More APPLY applications" }).click();
    await compare.getByLabel("Fictional Applicant 6").check();
    await compare.getByLabel("Fictional Applicant 7").check();
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    await compare.getByLabel("Unverified profile title (unverified profile title)").check();
    await compare.getByRole("button", { name: "More saved HUNT profiles" }).click();
    await compare.getByText("No saved HUNT profiles on this page.").waitFor();
    await compare.getByRole("button", { name: "Previous saved HUNT profiles" }).click();
    assert.equal(await compare.getByLabel("Unverified profile title (unverified profile title)").isChecked(), true);
    assert.equal(await compare.getByLabel("Fictional Applicant 8").isDisabled(), true);
    await compare.getByRole("button", { name: "Previous APPLY applications" }).click();
    assert.equal(await compare.getByLabel("Fictional Applicant 5").isChecked(), true);
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    const table = compare.getByRole("table", { name: "Candidate assessment comparison" });
    await table.waitFor();
    const tableRegion = compare.getByRole("region", { name: "Scrollable candidate assessment comparison" });
    await page.setViewportSize({ width: 320, height: 720 });
    assert.equal(await tableRegion.getAttribute("tabindex"), "0");
    const tableWidth = await tableRegion.evaluate(element => ({scroll: element.scrollWidth, client: element.clientWidth, viewport: innerWidth}));
    assert.equal(tableWidth.scroll > tableWidth.client && tableWidth.client <= tableWidth.viewport, true, JSON.stringify(tableWidth));
    await tableRegion.focus();
    assert.equal(await tableRegion.evaluate(element => document.activeElement === element), true);
    await page.setViewportSize({ width: 1280, height: 720 });
    await table.getByText("FICTIONAL MOCK ASSESSMENT", { exact: false }).waitFor();
    await table.getByText("No saved assessment. Scores and evidence are unavailable.").first().waitFor();
    await table.getByText("Original AI score: 80 / 100.").waitFor();
    await table.getByText("Captured question: Describe a project.").waitFor();
    await table.getByText("Captured screening questionnaire revision: 1.").waitFor();
    await table.getByText("Recruiter-adjusted score: 75 / 100 (manual override).").waitFor();
    assert.equal(await table.getByRole("meter", { name: "Original AI score for Python: Fictional Applicant 5" }).getAttribute("value"), "80");
    assert.equal(await table.getByRole("meter", { name: "Recruiter-adjusted score for Python: Fictional Applicant 5" }).getAttribute("value"), "75");
    assert.equal(await table.getByRole("meter", { name: "Original AI score for Python: Unverified profile title" }).getAttribute("value"), "0");
    assert.equal(await table.getByRole("meter", { name: "Recruiter-adjusted score for Python: Unverified profile title" }).getAttribute("value"), "0");
    assert.equal(await table.getByRole("meter", { name: /score for Design:/ }).count(), 0);
    await table.getByText("Original AI score: Not available.").first().waitFor();
    await table.getByText("Override reason: Fictional review rationale.", { exact: false }).waitFor();
    await table.getByText("Design example missing").waitFor();
    await table.getByText("Recruiter-submitted evidence (unverified):", { exact: false }).waitFor();
    // Refreshing a selected source page cannot leave an old label attached to
    // a still-visible comparison. Keep off-page selections, then compare again.
    hunt.source_title = "Updated fictional profile title";
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    assert.equal(await table.count(), 0);
    assert.equal(await compare.getByLabel("Updated fictional profile title (unverified profile title)").isChecked(), true);
    await compare.getByRole("list", { name: "Selected candidates" }).getByText("HUNT: Updated fictional profile title", { exact: false }).waitFor();
    assert.equal(await compare.getByText("4 of 4 candidates selected.").count(), 1);
    hunt.source_title = "Unverified profile title";
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    assert.equal(await compare.getByLabel("Unverified profile title (unverified profile title)").isChecked(), true);
    // A radar is drawn only from a single candidate's complete captured values.
    mode = "radar";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await table.getByRole("rowheader", { name: /Python.*Captured definitions or weights differ/ }).waitFor();
    const totals = compare.getByRole("table", {name:"Unweighted and weighted competency totals"});
    await totals.getByRole("row", {name:"Fictional Applicant 5 (APPLY) 60 / 100 58.33 / 100 63 / 100 61 / 100"}).waitFor();
    await totals.getByRole("row", {name:"Unverified profile title (HUNT, unverified profile title) Not available Not available Not available Not available"}).waitFor();
    const visualizations = compare.getByRole("region", { name: "Competency visualizations" });
    const radar = visualizations.getByRole("region", { name: "Competency visualization for Fictional Applicant 5" });
    await radar.getByText("Captured framework revision 1.", { exact: false }).waitFor();
    await page.setViewportSize({ width: 320, height: 720 });
    assert.equal(await visualizations.evaluate(node => node.scrollWidth <= node.clientWidth), true);
    await page.setViewportSize({ width: 1280, height: 720 });
    assert.equal(await radar.locator(".radar-original").count(), 1);
    assert.equal(await radar.locator(".radar-adjusted").count(), 1);
    await radar.getByRole("row", { name: "1. Python 40% 80 / 100 75 / 100 (manual override)" }).waitFor();
    await radar.getByRole("row", { name: "3. Delivery 25% 40 / 100 40 / 100 (no override)" }).waitFor();
    const huntRadar = visualizations.getByRole("region", { name: "Competency visualization for Unverified profile title" });
    await huntRadar.getByText("At least three captured competencies are needed for a radar chart.").waitFor();
    assert.equal(await huntRadar.locator(".radar-original").count(), 0);
    const overlay = visualizations.getByRole("region", { name: "Combined competency radar" });
    await overlay.getByText("Combined chart unavailable:", {exact:false}).waitFor();
    assert.equal(await overlay.locator(".overlay-polygon").count(), 0);
    mode = "overlay";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await totals.getByRole("row", {name:"Unverified profile title (HUNT, unverified profile title) 33.33 / 100 33.33 / 100 31 / 100 31 / 100"}).waitFor();
    assert.equal(await table.getByText("Captured definitions or weights differ across candidates; review separately.").count(), 0);
    await overlay.getByRole("table", {name:"Captured original AI scores for the shared framework"}).waitFor();
    assert.equal(await overlay.locator(".overlay-polygon").count(), 2);
    await overlay.getByText("No saved assessment for:", {exact:false}).waitFor();
    await overlay.getByRole("row", {name:/1\. Python \(40%\).*80 \/ 100.*0 \/ 100/}).waitFor();
    await overlay.getByLabel("Effective scores (original unless manually overridden)").check();
    await overlay.getByRole("row", {name:/1\. Python \(40%\).*75 \/ 100 \(manual override\).*0 \/ 100 \(no override\)/}).waitFor();
    mode = "overlay-four";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await overlay.getByRole("table", {name:"Captured original AI scores for the shared framework"}).waitFor();
    assert.equal(await overlay.locator(".overlay-polygon").count(), 4);
    assert.equal(await overlay.getByRole("columnheader").count(), 5);
    await overlay.locator("svg text").getByText("1 Python", {exact:true}).waitFor({state:"attached"});
    for (const width of [1024, 1280, 1366, 1440, 1920]) {
      await page.setViewportSize({width, height:900});
      const layout = await compare.evaluate(node => {
        const work = document.querySelector("main.work"), totals = node.querySelector('.comparison-totals'),
          details = node.querySelector('.comparison-details'), chart = node.querySelector('.comparison-overlay svg');
        return {work:work.getBoundingClientRect().width, compare:node.clientWidth, scroll:node.scrollWidth,
          totalCells:[...totals.querySelectorAll('thead th')].map(x=>x.getBoundingClientRect().width),
          detailCells:[...details.querySelectorAll('thead th')].map(x=>x.getBoundingClientRect().width),
          chart:chart.getBoundingClientRect().width};
      });
      assert.ok(layout.work >= Math.min(width - 50, 1678), JSON.stringify(layout));
      assert.ok(layout.scroll <= layout.compare + 1, JSON.stringify(layout));
      assert.ok(layout.totalCells.slice(1).every(value => value >= 145), JSON.stringify(layout));
      assert.ok(layout.detailCells.slice(1).every(value => value >= 235), JSON.stringify(layout));
      assert.ok(layout.chart >= 300, JSON.stringify(layout));
      assert.equal(await table.locator("tbody td p").first().evaluate(node => getComputedStyle(node).overflowWrap), "break-word");
      const totalsRegion = compare.getByRole("region", {name:"Scrollable competency totals"});
      if (await totalsRegion.evaluate(node => node.scrollWidth > node.clientWidth + 1)) {
        await totalsRegion.evaluate(node => { node.scrollLeft = 0; });
        await compare.getByRole("button", {name:"Scroll competency totals right"}).click();
        assert.ok(await totalsRegion.evaluate(node => node.scrollLeft) > 0);
        await totalsRegion.evaluate(node => { node.scrollLeft = node.scrollWidth; });
        assert.equal(await totalsRegion.evaluate(node => node.querySelector('thead th:last-child').getBoundingClientRect().right <= node.getBoundingClientRect().right + 1), true);
      }
      const scrollRegion = compare.getByRole("region", {name:"Scrollable candidate assessment comparison"});
      await scrollRegion.focus();
      assert.equal(await scrollRegion.evaluate(node => document.activeElement === node), true);
      if (await scrollRegion.evaluate(node => node.scrollWidth > node.clientWidth + 1)) {
        await scrollRegion.evaluate(node => { node.scrollLeft = 0; });
        await page.keyboard.press("ArrowRight");
        await page.waitForFunction(node => node.scrollLeft > 0, await scrollRegion.elementHandle());
        await page.waitForTimeout(250); // Let Chromium's keyboard scroll animation settle.
        await scrollRegion.evaluate(node => { node.scrollLeft = 0; });
        await compare.getByRole("button", {name:"Scroll candidate comparison right"}).click();
        const rightOffset = await scrollRegion.evaluate(node => node.scrollLeft);
        assert.ok(rightOffset > 0);
        await compare.getByRole("button", {name:"Scroll candidate comparison left"}).click();
        assert.ok(await scrollRegion.evaluate(node => node.scrollLeft) < rightOffset);
      }
      await scrollRegion.evaluate(node => { node.scrollLeft = node.scrollWidth; });
      assert.equal(await scrollRegion.evaluate(node => {
        const last = node.querySelector('thead th:last-child').getBoundingClientRect(), region = node.getBoundingClientRect();
        return last.right <= region.right + 1 && last.left >= region.left - 1;
      }), true);
      if (process.env.COMPARISON_VISUAL_DIR && [1280, 1920].includes(width)) {
        await overlay.screenshot({path:`${process.env.COMPARISON_VISUAL_DIR}/comparison-overlay-${width}.png`});
        await scrollRegion.evaluate(node => { node.scrollLeft = 0; node.previousElementSibling.scrollIntoView({block:"start"}); });
        await page.screenshot({path:`${process.env.COMPARISON_VISUAL_DIR}/comparison-table-${width}.png`});
      }
    }
    await page.setViewportSize({width:320, height:720});
    assert.equal(await visualizations.evaluate(node => node.scrollWidth <= node.clientWidth), true);
    await page.setViewportSize({width:1280, height:720});
    mode = "overlay-five";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await overlay.getByRole("row", {name:/5\. Collaboration \(20%\).*50 \/ 100.*50 \/ 100/}).waitFor();
    await overlay.locator("svg text").getByText("4 Leadership", {exact:true}).waitFor({state:"attached"});
    await overlay.locator("svg text").getByText("5 Collaborati…", {exact:true}).waitFor({state:"attached"});
    await overlay.getByRole("rowheader", {name:"5. Collaboration (20%)"}).waitFor();
    assert.equal(await overlay.locator("svg").evaluate(svg => {
      const view = svg.viewBox.baseVal;
      return [...svg.querySelectorAll("text")].every(text => {const box = text.getBBox(); return box.x >= view.x - 1 && box.y >= view.y - 1 && box.x + box.width <= view.x + view.width + 1 && box.y + box.height <= view.y + view.height + 1;});
    }), true, "Five-axis chart labels must not clip.");
    mode = "overlay-ten";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await overlay.getByRole("rowheader", {name:"6. Communication (10%)"}).waitFor();
    await overlay.locator("svg text").getByText("6 Commu…", {exact:true}).waitFor({state:"attached"});
    await radar.getByRole("rowheader", {name:"6. Communication"}).waitFor();
    await radar.locator("svg text").getByText("6 Commu…", {exact:true}).waitFor({state:"attached"});
    await totals.getByRole("row", {name:"Fictional Applicant 5 (APPLY) 60 / 100 59.5 / 100 60 / 100 59.5 / 100"}).waitFor();
    await totals.getByRole("row", {name:"Unverified profile title (HUNT, unverified profile title) 52 / 100 52 / 100 52 / 100 52 / 100"}).waitFor();
    for (const width of [320, 1024, 1280, 1920]) {
      await page.setViewportSize({width, height:900});
      assert.equal(await overlay.locator("svg").evaluate(svg => {
        const view = svg.viewBox.baseVal, boxes = [...svg.querySelectorAll("text")].map(text => text.getBBox());
        const contained = boxes.every(box => box.x >= view.x - 1 && box.y >= view.y - 1 && box.x + box.width <= view.x + view.width + 1 && box.y + box.height <= view.y + view.height + 1);
        const separated = boxes.every((a,i) => boxes.slice(i+1).every(b => a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y));
        return boxes.length === 10 && contained && separated;
      }), true, `Ten-axis chart labels must remain visible and separate at ${width}px.`);
      if (process.env.COMPARISON_VISUAL_DIR && [1280, 1920].includes(width)) await overlay.screenshot({path:`${process.env.COMPARISON_VISUAL_DIR}/comparison-ten-${width}.png`});
    }
    await page.setViewportSize({width:1280, height:720});
    mode = "overlay-missing";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await overlay.getByText("At least two candidates need complete scores for this chart.").waitFor();
    assert.equal(await overlay.locator(".overlay-polygon").count(), 0);
    mode = "radar-missing";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await radar.getByText("Original AI chart unavailable: at least one score is missing.").waitFor();
    await radar.getByText("Effective score chart unavailable: at least one score is missing.").waitFor();
    assert.equal(await radar.locator(".radar-original, .radar-adjusted").count(), 0);
    await radar.getByRole("row", { name: "3. Delivery 25% Not available Not available (no override)" }).waitFor();
    mode = "radar-filled";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await totals.getByRole("row", {name:"Fictional Applicant 5 (APPLY) Not available 45 / 100 Not available 51 / 100"}).waitFor();
    await radar.getByRole("row", { name: "3. Delivery 25% Not available 0 / 100 (manual override)" }).waitFor();
    assert.equal(await radar.locator(".radar-original").count(), 0);
    assert.equal(await radar.locator(".radar-adjusted").count(), 1);
    mode = "radar-no-override";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await radar.getByText("No manual overrides; effective scores match the original AI scores.").waitFor();
    assert.equal(await radar.locator(".radar-original").count(), 1);
    assert.equal(await radar.locator(".radar-adjusted").count(), 0);
    // A manual score can exist even when the original AI score is missing.
    mode = "missing-original-override";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    const designAdjusted = table.getByRole("meter", { name: "Recruiter-adjusted score for Design: Fictional Applicant 5" });
    await designAdjusted.waitFor();
    assert.equal(await designAdjusted.getAttribute("value"), "0");
    assert.equal(await table.getByRole("meter", { name: "Original AI score for Design: Fictional Applicant 5" }).count(), 0);
    await table.getByText("Fictional manual review", { exact: false }).waitFor();
    mode = "ok";
    await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await table.getByText("Recruiter-adjusted score: 75 / 100 (manual override).").waitFor();
    // A workspace-wide operation disables the comparison. Previously shown
    // evidence must disappear immediately and require a fresh comparison.
    const upload = page.locator('#job-form input[type="file"]');
    prepareUpload(); await upload.setInputFiles({name:"fictional.pdf",mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nfictional fixture\n%%EOF")}); await uploadHeld;
    await compare.getByText("Candidate comparison is temporarily unavailable.").waitFor();
    assert.equal(await table.count(), 0); assert.equal(await compare.getByRole("meter").count(), 0); assert.equal(await visualizations.count(), 0); assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    releaseUpload(); await upload.waitFor({state:"visible"}); await page.waitForFunction(() => !document.querySelector('#job-form input[type="file"]').disabled);
    assert.equal(await table.count(), 0); assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    assert.equal(await compare.getByText("Fictional Applicant 5").count(), 0);
    await reloadFour();
    await compare.getByRole("button", { name: "Compare selected candidates" }).click(); await table.waitFor();

    // A response already in flight when the workspace is disabled must not
    // reappear after the workspace becomes available again, even if the
    // server denies access after the browser has aborted the old request.
    mode = "disabled-denial"; prepareHold(); await compare.getByRole("button", { name: "Compare selected candidates" }).click(); await held;
    prepareUpload(); await upload.setInputFiles({name:"fictional.pdf",mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nfictional fixture\n%%EOF")}); await uploadHeld;
    await compare.getByText("Candidate comparison is temporarily unavailable.").waitFor();
    releaseHeld(); await page.waitForTimeout(100); assert.equal(await table.count(), 0);
    releaseUpload(); await page.waitForFunction(() => !document.querySelector('#job-form input[type="file"]').disabled);
    await page.waitForTimeout(100); assert.equal(await table.count(), 0);
    assert.equal(await compare.getByLabel("Selected candidates").count(), 0); assert.equal(await compare.getByText("Fictional Applicant 5").count(), 0);
    mode = "ok"; await reloadFour(); await compare.getByRole("button", { name: "Compare selected candidates" }).click(); await table.waitFor();
    // Psychometric results are opt-in, remain distinct from AI scores, and an
    // unavailable psychometric service must not hide the existing comparison.
    const psych = table.getByRole("region", { name: "Psychometric assessments" });
    await psych.nth(0).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(0).getByText("Fictional demonstration only; not validated; not for hiring.").waitFor();
    await psych.nth(0).getByText("Core index: 66.67", { exact: false }).waitFor();
    await psych.nth(1).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(1).getByText("No response has been submitted; no result is available.").waitFor();
    await psych.nth(1).getByText("response version 0", { exact: false }).waitFor();
    await psych.nth(2).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(2).getByText("No psychometric assessments assigned.").waitFor();
    psychError = true;
    await psych.nth(0).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(0).getByText("Could not load psychometric assessments.", { exact: false }).waitFor();
    assert.equal(await psych.nth(0).getByText("Core index: 66.67", { exact: false }).count(), 0);
    psychError = false;
    await psych.nth(0).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(0).getByText("Core index: 66.67", { exact: false }).waitFor();
    assert.equal(await table.getByText("Original AI score: 80 / 100.").count(), 1);
    psychUnavailable = true;
    await psych.nth(0).getByRole("button", { name: "Load psychometric assessments" }).click();
    await psych.nth(0).getByText("Psychometric assessments are disabled or unavailable.").waitFor();
    assert.equal(await psych.nth(0).getByText("Core index: 66.67", { exact: false }).count(), 0);
    assert.equal(await table.getByText("Original AI score: 80 / 100.").count(), 1);
    psychUnavailable = false;
    mode = "unavailable"; await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await compare.getByText("Candidate service is unavailable.", { exact: false }).waitFor();
    assert.equal(await table.count(), 0);
    await compare.getByRole("button", { name: "Load APPLY applications" }).click();
    await compare.getByLabel("Fictional Applicant 5").check();
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    await compare.getByLabel("Unverified profile title (unverified profile title)").check();
    mode = "changed"; await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await compare.getByText("An assessment changed.", { exact: false }).waitFor();
    assert.equal(await table.count(), 0);
    // A delayed denial from A must not clear B or a later return to A.
    mode = "scope-denial"; prepareHold(); await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await held;
    await page.evaluate(() => { sessionStorage.setItem("session", "fictional-recruiter-token-2"); window.dispatchEvent(new Event("pageshow")); });
    await compare.waitFor({state:"detached"});
    await page.getByText("View requisition details").click();
    await compare.getByText("0 of 4 candidates selected.").waitFor();
    await page.evaluate(() => { sessionStorage.setItem("session", "fictional-recruiter-token"); window.dispatchEvent(new Event("pageshow")); });
    await compare.waitFor({state:"detached"});
    await page.getByText("View requisition details").click();
    await compare.getByText("0 of 4 candidates selected.").waitFor();
    releaseHeld(); await page.waitForTimeout(200);
    assert.equal(await table.count(), 0); assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    assert.equal(await compare.getByText("Fictional Applicant 5").count(), 0);
    assert.equal(await compare.getByRole("button", { name: "Load APPLY applications" }).isEnabled(), true);

    // A hung request clears selection and fails closed after the bounded timeout.
    mode = "ok";
    await compare.getByRole("button", { name: "Load APPLY applications" }).click();
    await compare.getByLabel("Fictional Applicant 5").check();
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    await compare.getByLabel("Unverified profile title (unverified profile title)").check();
    mode = "timeout"; prepareHold(); await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await held;
    await compare.getByText("The candidate request timed out.", { exact: false }).waitFor({ timeout: 22000 });
    assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    releaseHeld(); await page.waitForTimeout(200); assert.equal(await table.count(), 0);

    // Access denial wins over a different in-flight response and clears all data.
    mode = "ok";
    await compare.getByRole("button", { name: "Load APPLY applications" }).click();
    await compare.getByLabel("Fictional Applicant 5").check();
    await compare.getByRole("button", { name: "Load saved HUNT profiles" }).click();
    await compare.getByLabel("Unverified profile title (unverified profile title)").check();
    mode = "held"; prepareHold(); await compare.getByRole("button", { name: "Compare selected candidates" }).click();
    await held; await compare.getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    releaseHeld(); await page.waitForTimeout(200);
    assert.equal(await table.count(), 0); assert.equal(await compare.getByLabel("Selected candidates").count(), 0);
    console.log("PASS: fictional comparison, workspace disable and delayed response, pagination, missing data, failures, timeout, session change and denial race");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
