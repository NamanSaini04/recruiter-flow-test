// Fictional data only. API traffic is intercepted and external requests are blocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [client, job, owner, applicant, interviewId, questionId, grant, interviewer, scoreRequest] = Array.from({ length: 9 }, (_, i) => id(i + 1));
const root = `/clients/${client}/jobs/${job}`, ownerRoot = `/module9/interviewer${root}/interviews/${interviewId}`;
const framework = { competencies: [{ name: "Planning", description: "Fictional planning", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Planning", question: "Describe a fictional project.", evaluation_guidance: "Review the example." }] };
const interview = { id: interviewId, candidate_kind: "apply", candidate_id: applicant, status: "scheduled", revision: 1, scheduled_at: "2026-12-29T10:00:00Z", duration_minutes: 60, interviewer_name: "Fictional interviewer", notes: "", questions: [{ id: questionId, competency_name: "Planning", question: "Describe a fictional project." }], answers: [], evaluations: [], framework_revision: 1, framework, framework_approved_by: owner, framework_approved_at: "2026-12-24T09:00:00Z", created_by: owner, created_at: "2026-12-24T10:00:00Z", updated_by: owner, updated_at: "2026-12-24T10:00:00Z" };

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13192");
  if (url.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(url.hostname) || url.username || url.password) throw new Error("Loopback frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(12000);
  let assignment = null, savedBody = null, denied = false, calls = 0;
  await page.route("**/*", route => { const req = route.request(); return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort(); });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), parsed = new URL(req.url()), path = parsed.pathname, method = req.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,PUT,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    let data = {}, status = 200;
    if (path === "/clients") data = [{ id: client, name: "Fictional client" }];
    else if (path === `/clients/${client}/jobs`) data = [{ id: job, client_id: client, owner_id: owner, title: "Fictional role", location: "Dubai", status: "Active", competency_framework: framework, competency_revision: 1, competency_approved_at: interview.framework_approved_at, competency_approved_by: owner, screening_questionnaire: questionnaire, screening_revision: 1, screening_competency_revision: 1, screening_approved_at: interview.framework_approved_at, screening_approved_by: owner }];
    else if (path.endsWith("/application-link")) status = 404;
    else if (path === root + "/applications") data = { applications: [{ id: applicant, job_id: job, candidate_name: "Fictional candidate", candidate_email: "fictional@example.test", status: "Applied", submitted_at: "2026-12-23T10:00:00Z", answers: [{ question_id: 1, answer: "Fictional answer" }] }], has_more: false };
    else if (path === root + "/interviews" && method === "GET") data = { interviews: [interview], has_more: false };
    else if (path === root + `/interviews/${interviewId}` && method === "GET") data = interview;
    else if (path === ownerRoot + "/assignments" && method === "POST") {
      const body = req.postDataJSON(); assert.equal(body.grant_id, grant); assert.equal(body.candidate_kind, "apply"); calls++;
      if (!savedBody) { savedBody = body; assignment = { id: body.id, client_id: client, job_id: job, interview_id: interviewId, grant_id: grant, interviewer_id: interviewer, candidate_kind: "apply", state: "active", revision: 1, created_by: owner, created_at: "2026-12-24T10:00:00Z", revoked_by: null, revoked_at: null }; return route.abort("failed"); }
      assert.deepEqual(body, savedBody); data = assignment;
    }
    else if (path === ownerRoot + "/assignments" && method === "GET") { if (denied) { status = 403; data = { detail: "Unavailable" }; } else data = { items: assignment ? [assignment] : [], has_more: false }; }
    else if (path === ownerRoot + "/scorecards" && method === "GET") data = { items: assignment ? [{ assignment_id: assignment.id, interview_id: interviewId, client_id: client, job_id: job, candidate_kind: "apply", interviewer_id: interviewer, revision: 1, request_id: scoreRequest, actor_id: interviewer, created_at: "2026-12-24T11:00:00Z", evaluations: [{ competency_name: "Planning", rating: 4, evidence: "Fictional human evidence", note: "" }] }] : [], has_more: false };
    else if (path === ownerRoot + "/assignments/history" && method === "GET") data = { events: [], has_more: false };
    else if (assignment && path === `/module9/interviewer/assignments/${assignment.id}/revoke` && method === "POST") { assert.equal(req.postDataJSON().expected_revision, 1); assignment = { ...assignment, state: "revoked", revision: 2, revoked_by: owner, revoked_at: "2026-12-24T12:00:00Z" }; data = assignment; }
    else { status = 404; data = { detail: "Unavailable" }; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) }).catch(() => {});
  });
  try {
    await page.goto(url.href, { waitUntil: "domcontentloaded", timeout: 30000 }); await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href, { waitUntil: "domcontentloaded", timeout: 30000 }); await page.getByText("View requisition details").click();
    const interviews = page.getByRole("region", { name: "Interview management" });
    await interviews.getByRole("button", { name: "Load APPLY interview candidates" }).click(); await interviews.getByLabel("Interview candidate").selectOption(applicant);
    await interviews.getByRole("button", { name: "Load candidate interviews" }).click(); await interviews.getByRole("button", { name: "Open interview", exact: true }).click();
    const panel = interviews.getByRole("region", { name: "Interviewer assignments" });
    await panel.getByLabel("Existing fictional interviewer role-grant ID").fill(grant); await panel.getByRole("button", { name: "Assign interviewer" }).click();
    await panel.getByText("The change could not be confirmed", { exact: false }).waitFor();
    const stored = await page.evaluate(() => Object.entries(sessionStorage).filter(([key]) => key.startsWith("m9-interview-pending:")));
    assert.equal(stored.length, 1); assert.equal(stored[0][1], assignment.id); assert.equal(JSON.stringify(stored).includes(grant), false); assert.equal(JSON.stringify(stored).includes("fictional-recruiter-token"), false);
    await panel.getByRole("button", { name: "Load assignment metadata" }).click(); await panel.getByText("The unconfirmed assignment was found", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Load interviewer scorecards" }).click(); await panel.getByText("Fictional human evidence", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Revoke access" }).click(); await panel.getByText("Assignment revoked.").waitFor(); assert.equal(calls, 1);
    await panel.getByRole("button", { name: "Load assignment metadata" }).click(); await panel.getByText("revoked", { exact: false }).first().waitFor();
    interview.status = "cancelled"; interview.revision = 2;
    await interviews.getByRole("button", { name: "Load candidate interviews" }).click(); await interviews.getByRole("button", { name: "Open interview", exact: true }).click();
    await panel.getByText("This interview is canceled.", { exact: false }).waitFor(); assert.equal(await panel.getByRole("button", { name: "Assign interviewer" }).isDisabled(), true);
    await panel.getByRole("button", { name: "Load interviewer scorecards" }).click(); await panel.getByText("Fictional human evidence", { exact: false }).waitFor();
    denied = true; await panel.getByRole("button", { name: "Load assignment metadata" }).click();
    await page.waitForTimeout(200); assert.equal(await panel.getByText("Fictional human evidence", { exact: false }).count(), 0);
    console.log("PASS: fictional recruiter assignment recovery, separate scorecard, revocation and access clearing");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
