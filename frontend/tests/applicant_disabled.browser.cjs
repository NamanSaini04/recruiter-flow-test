// Fictional browser checks. All API requests are intercepted; the workspace's
// ordinary busy state is not an authorization or session revocation signal.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const OWNER = "10000000-0000-4000-8000-000000000004";
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }] };
const applicant = { id: APP, job_id: JOB, candidate_name: "Fictional Applicant", candidate_email: "fictional@example.test", status: "Applied",
  submitted_at: "2026-12-23T10:00:00Z", screening_revision: 1, answers: [{ question_id: 1, answer: "Built a fictional report." }] };
function gate(status = 200) {
  let release, reached;
  return { status, hit: new Promise(resolve => { reached = resolve; }), wait: new Promise(resolve => { release = resolve; }),
    mark: () => reached(), finish: () => release() };
}

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage({ acceptDownloads: true }); page.setDefaultTimeout(10000);
  let nextList = null, nextCv = null, nextJd = null, nextContext = null, downloads = 0;
  // Simulate a transport that still yields a response after cancellation so
  // the component must handle an observed denial from the same scope.
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = (input, options) => typeof input === "string" && input.endsWith("/assessment-context")
      ? original(input, { ...options, signal: undefined }) : original(input, options);
  });
  page.on("download", () => { downloads++; });
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    let data, status = 200, binary = false;
    if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Fictional Engineer", location: "Fictional location", status: "Active",
      competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER,
      screening_questionnaire: questionnaire, screening_revision: 1, screening_competency_revision: 1,
      screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) { status = 404; data = {}; }
    else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications`) {
      const current = nextList; nextList = null;
      if (current) { current.mark(); await current.wait; status = current.status; }
      data = status === 200 ? { applications: [applicant], has_more: false } : { detail: "Unavailable" };
    } else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}/assessment-context`) {
      const current = nextContext; nextContext = null;
      if (current) { current.mark(); await current.wait; status = current.status; }
      data = status === 200 ? { application_id: APP, job_id: JOB, screening_revision: 1, screening_questionnaire: questionnaire } : { detail: "Unavailable" };
    } else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}/review`) {
      data = { application_id: APP, job_id: JOB, stage: "Applied", assessment_id: null, overrides: [], events: [], has_more: false,
        adjusted_overall_score: null, adjusted_coverage: null };
    } else if (path === `/clients/${CLIENT}/jobs/${JOB}/applications/${APP}/cv`) {
      const current = nextCv; nextCv = null;
      if (current) { current.mark(); await current.wait; status = current.status; }
      binary = status === 200; data = binary ? "%PDF-1.4\nfictional\n%%EOF" : { detail: "Unavailable" };
    } else if (path === `/clients/${CLIENT}/jd-text`) {
      const current = nextJd; nextJd = null;
      if (current) { current.mark(); await current.wait; status = current.status; }
      data = { text: "Fictional role description." };
    } else { status = 404; data = {}; }
    return route.fulfill({ status, contentType: binary ? "application/pdf" : "application/json", headers: { "access-control-allow-origin": "*" },
      body: binary ? data : JSON.stringify(data) }).catch(() => {});
  });
  async function openWorkspace() {
    await page.goto(url.href);
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href);
    await page.getByText("View requisition details").click();
  }
  async function startWorkspaceBusy() {
    const current = nextJd = gate();
    await page.locator('input[accept=".pdf,.docx"]').setInputFiles({ name: "fictional.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nfictional\n%%EOF") });
    await current.hit;
    return current;
  }
  const section = () => page.getByRole("region", { name: "Candidate applications" });
  const listResponse = () => page.waitForResponse(response => new URL(response.url()).pathname === `/clients/${CLIENT}/jobs/${JOB}/applications`);
  try {
    await openWorkspace();
    const heldList = nextList = gate();
    await section().getByRole("button", { name: "Load applicants" }).click(); await heldList.hit;
    const busy = await startWorkspaceBusy();
    await section().getByText("Applicant details are temporarily unavailable", { exact: false }).waitFor();
    // Re-enable first: a read from before the disabled interval is still stale.
    busy.finish(); await page.getByText("Document extracted. Review before saving.").waitFor();
    const firstResponse = listResponse(); heldList.finish(); await firstResponse;
    await section().getByRole("button", { name: "Load applicants" }).waitFor();
    assert.equal(await page.getByText("Fictional Applicant", { exact: true }).count(), 0);
    await section().getByRole("button", { name: "Load applicants" }).click();
    await page.getByText("Fictional Applicant", { exact: true }).waitFor();
    await section().getByRole("button", { name: "Load or refresh review" }).click();
    await section().getByText("Current stage: Applied").waitFor();
    await section().getByLabel("Stage change reason").fill("Fictional unsaved reason");

    const heldCv = nextCv = gate();
    await section().getByRole("button", { name: "Download CV" }).click(); await heldCv.hit;
    const busyCv = await startWorkspaceBusy();
    await section().getByText("Applicant details are temporarily unavailable", { exact: false }).waitFor();
    assert.equal(await page.getByText("Fictional Applicant", { exact: true }).isVisible(), false);
    const cvResponse = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/applications/${APP}/cv`));
    heldCv.finish(); await cvResponse; await page.waitForTimeout(100);
    assert.equal(downloads, 0, "A CV response received while externally disabled must not start a download.");
    busyCv.finish(); await page.getByText("Fictional Applicant", { exact: true }).waitFor();
    assert.equal(downloads, 0);
    assert.equal(await section().getByLabel("Stage change reason").inputValue(), "Fictional unsaved reason");

    for (const deniedStatus of [503, 403, 404, 401]) {
      const denied = nextList = gate(deniedStatus);
      await section().getByRole("button", { name: "Refresh applicants" }).click(); await denied.hit;
      const busyDenied = await startWorkspaceBusy();
      await section().getByText("Applicant details are temporarily unavailable", { exact: false }).waitFor();
      const deniedResponse = listResponse(); denied.finish(); await deniedResponse;
      if (deniedStatus === 401) {
        busyDenied.finish();
        await page.waitForURL("**/login?expired=1");
        assert.equal(await page.getByText("Fictional Applicant", { exact: true }).count(), 0);
      } else {
        const jdResponse = page.waitForResponse(response => new URL(response.url()).pathname === `/clients/${CLIENT}/jd-text`);
        busyDenied.finish(); await jdResponse;
        await section().getByText(deniedStatus === 503 ? "Candidate service is unavailable." : "Candidate access is unavailable.", { exact: false }).waitFor();
        assert.equal(await page.getByText("Fictional Applicant", { exact: true }).count(), 0);
        await openWorkspace();
        await section().getByRole("button", { name: "Load applicants" }).click();
        await page.getByText("Fictional Applicant", { exact: true }).waitFor();
      }
    }
    // Restore the fictional session after the 401 case and simulate a context
    // denial arriving while the workspace is temporarily busy.
    await openWorkspace();
    await section().getByRole("button", { name: "Load applicants" }).click();
    const card = page.getByRole("group", { name: "Fictional Applicant" });
    const context = nextContext = gate(403);
    await card.locator("summary").filter({ hasText: "View screening answers" }).click(); await context.hit;
    const busyContext = await startWorkspaceBusy();
    await section().getByText("Applicant details are temporarily unavailable", { exact: false }).waitFor();
    const contextResponse = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/applications/${APP}/assessment-context`));
    context.finish(); await contextResponse; await page.waitForTimeout(100);
    busyContext.finish();
    await section().getByText("Candidate access is unavailable.", { exact: false }).waitFor();
    assert.equal(await page.getByText("Fictional Applicant", { exact: true }).count(), 0);
    console.log("PASS: fictional applicant masking, disabled-interval stale reads and downloads, and 401/403/404/503 handling");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
