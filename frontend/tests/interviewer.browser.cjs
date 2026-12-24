// Fictional records only. All API traffic is intercepted and external requests are blocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [client, job, interview, grant, interviewer, owner, assignmentId, candidate, q1, q2] = Array.from({ length: 10 }, (_, i) => id(i + 1));
const token = "fictional-interviewer-token";
const assignment = { id: assignmentId, client_id: client, job_id: job, interview_id: interview, grant_id: grant, interviewer_id: interviewer, candidate_kind: "apply", state: "active", revision: 1, created_by: owner, created_at: "2026-12-24T10:00:00Z", revoked_by: null, revoked_at: null };
const guide = { id: interview, candidate_kind: "apply", candidate_id: candidate, status: "scheduled", scheduled_at: "2026-12-29T10:00:00Z", duration_minutes: 60, questions: [{ id: q1, competency_name: "Planning", question: "Describe a fictional project." }, { id: q2, competency_name: "Delivery", question: "Describe a fictional result." }], framework_revision: 1, framework: { competencies: [{ name: "Planning", description: "Fictional planning", weight: 50 }, { name: "Delivery", description: "Fictional delivery", weight: 50 }] }, framework_approved_at: "2026-12-24T09:00:00Z", framework_approved_by: owner };

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13191");
  if (url.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(url.hostname) || url.username || url.password) throw new Error("Loopback frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(12000);
  let saved = null, firstBody = null, deny = false, attempts = 0;
  await page.route("**/*", route => { const req = route.request(); return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort(); });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), parsed = new URL(req.url()), path = parsed.pathname, method = req.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    let data, status = 200;
    if (path === "/session" && method === "POST") { assert.deepEqual(req.postDataJSON(), { email: "interviewer@example.test", password: "fictional password" }); data = { access_token: token }; }
    else {
      assert.equal(req.headers().authorization, `Bearer ${token}`);
      if (path === "/logout" && method === "POST") data = {};
      else if (path === "/module9/interviewer/assignments" && method === "GET") { assert.equal(parsed.searchParams.get("candidate_kind"), "apply"); if (deny) { status = 403; data = { detail: "Unavailable" }; } else data = { items: [assignment], has_more: false }; }
      else if (path === `/module9/interviewer/assignments/${assignmentId}` && method === "GET") data = { assignment, interview: guide, scorecard: saved };
      else if (path === `/module9/interviewer/assignments/${assignmentId}/history` && method === "GET") data = { items: saved ? [saved] : [], has_more: false };
      else if (path === `/module9/interviewer/assignments/${assignmentId}/scorecards` && method === "POST") {
        const body = req.postDataJSON(); attempts++;
        assert.equal(body.candidate_kind, "apply"); assert.equal(body.expected_revision, 0);
        assert.deepEqual(body.evaluations, [{ competency_name: "Planning", rating: 4, evidence: "Fictional observed evidence", note: "" }]);
        assert.deepEqual(Object.keys(body).sort(), ["candidate_kind", "evaluations", "expected_revision", "request_id"]);
        if (!firstBody) { firstBody = body; saved = { assignment_id: assignmentId, interview_id: interview, client_id: client, job_id: job, candidate_kind: "apply", interviewer_id: interviewer, revision: 1, request_id: body.request_id, actor_id: interviewer, created_at: "2026-12-24T11:00:00Z", evaluations: body.evaluations }; return route.abort("failed"); }
        assert.deepEqual(body, firstBody); data = saved;
      } else { status = 404; data = { detail: "Unavailable" }; }
    }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) }).catch(() => {});
  });
  try {
    await page.goto(new URL("/interviewer", url).href, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByLabel("Fictional local email").fill("interviewer@example.test"); await page.getByLabel("Password").fill("fictional password"); await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.getByRole("button", { name: "Load assigned APPLY interviews" }).click(); await page.getByRole("button", { name: "Open assigned interview" }).click();
    await page.getByText("Describe a fictional project.").waitFor(); await page.getByLabel("Rating for Planning").selectOption("4"); await page.getByLabel("Evidence for Planning").fill("Fictional observed evidence");
    await page.getByRole("button", { name: "Save scorecard" }).click(); await page.getByText("This scorecard save is unconfirmed", { exact: false }).waitFor();
    assert.equal(await page.getByLabel("Rating for Planning").isDisabled(), true); await page.getByRole("button", { name: "Retry same scorecard" }).click();
    await page.getByText("Human scorecard saved as a separate version", { exact: false }).waitFor(); assert.equal(attempts, 2); await page.getByText("Latest scorecard version: 1.").waitFor();
    await page.getByRole("button", { name: "Load scorecard history" }).click(); await page.getByRole("region", { name: "Scorecard history" }).getByText("Planning: 4/5.", { exact: false }).waitFor();
    deny = true; await page.getByRole("button", { name: "Load assigned APPLY interviews" }).click(); await page.getByText("Interviewer access is disabled or unavailable.").waitFor();
    assert.equal(await page.getByText("Fictional observed evidence").count(), 0); assert.equal(await page.getByRole("button", { name: "Sign in", exact: true }).count(), 1);
    assert.equal(await page.evaluate(() => JSON.stringify(sessionStorage).includes("fictional-interviewer-token")), false);
    console.log("PASS: fictional assigned interviewer, partial evidence, same-ID retry and access clearing");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
