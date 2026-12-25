// Fictional browser test: every API request is intercepted; no external service is contacted.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001";
const CLIENT2 = "10000000-0000-4000-8000-000000000002";
const JOB = "10000000-0000-4000-8000-000000000003";
const OWNER = "10000000-0000-4000-8000-000000000004";
const A = "fictional-onboarding-user-a", B = "fictional-onboarding-user-b";
async function main() {
  const target = new URL(process.env.TEST_URL || "http://127.0.0.1:13222");
  if (target.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(target.hostname) || target.username || target.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage(); page.setDefaultTimeout(12000);
  const records = { [A]: { clients: [], jobs: {} }, [B]: { clients: [{ id: CLIENT2, name: "Fictional second client" }], jobs: { [CLIENT2]: [] } } };
  let deny = false;
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === target.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname, method = req.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    const token = (req.headers().authorization || "").replace(/^Bearer /, "");
    assert.ok([A, B].includes(token));
    const account = records[token];
    let status = 200, data;
    if (path === "/clients" && method === "GET") { status = deny ? 403 : 200; data = deny ? { detail: "Access unavailable." } : account.clients; }
    else if (path === "/clients" && method === "POST" && token === A) {
      data = { id: CLIENT, name: req.postDataJSON().name }; account.clients.push(data); account.jobs[CLIENT] = []; status = 201;
    } else if (path === `/clients/${CLIENT}/jobs` && method === "POST" && token === A) {
      const body = req.postDataJSON(); data = { id: JOB, client_id: CLIENT, owner_id: OWNER, title: body.title, location: body.location, status: "Draft" };
      account.jobs[CLIENT].push(data); status = 201;
    } else if (method === "GET" && path.startsWith("/clients/") && path.endsWith("/jobs")) {
      const id = path.split("/")[2]; assert.ok(Object.hasOwn(account.jobs, id)); data = account.jobs[id];
    } else { status = 404; data = { detail: "Not found." }; }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) });
  });
  const section = () => page.getByRole("region", { name: "Get started" });
  const step = label => section().locator("li").filter({ has: page.getByText(label, { exact: true }) });
  async function check(label, status) { await step(label).getByText(status, { exact: true }).waitFor(); }
  try {
    await page.goto(target.href); await page.evaluate(token => sessionStorage.setItem("session", token), A); await page.goto(new URL("/workspace", target).href);
    await check("Add a client", "Next step"); await check("Save a job", "Not started");
    await page.getByLabel("New client name").fill("Fictional first client"); await page.getByRole("button", { name: "Add client", exact: true }).click();
    await check("Add a client", "Complete"); await check("Save a job", "Next step");
    await page.reload(); await check("Add a client", "Complete"); await check("Save a job", "Next step");
    await page.getByLabel("Role title").fill("Fictional engineer"); await page.getByLabel("Location", { exact: true }).fill("Fictional location"); await page.getByRole("button", { name: "Save draft", exact: true }).click();
    await check("Save a job", "Complete"); await check("Activate a job", "Next step");
    await section().getByRole("button", { name: "Review a draft job" }).click();
    await page.getByText("Edit the requisition to add a competency framework", { exact: false }).waitFor();
    await page.reload(); await check("Save a job", "Complete"); await check("Activate a job", "Next step");
    records[A].jobs[CLIENT][0].status = "Active";
    records[A].clients.push({ id: CLIENT2, name: "Fictional alternate client" });
    records[A].jobs[CLIENT2] = [];
    await page.reload(); await check("Activate a job", "Complete");
    await page.getByRole("button", { name: "Fictional alternate client" }).click();
    await check("Save a job", "Next step"); await check("Activate a job", "Not started");
    await page.getByRole("button", { name: "Fictional first client" }).click();
    await check("Activate a job", "Complete");
    await page.evaluate(token => sessionStorage.setItem("session", token), B); await page.reload();
    await check("Add a client", "Complete"); await check("Save a job", "Next step"); await check("Activate a job", "Not started");
    assert.equal(await section().getByRole("button", { name: "Review a draft job" }).count(), 0);
    assert.equal(await page.getByText("Fictional first client", { exact: true }).count(), 0);
    await page.setViewportSize({ width: 375, height: 812 });
    for (const item of await section().locator("li").all()) {
      const box = await item.boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= 375, "Setup steps stay within a mobile viewport.");
    }
    deny = true; await page.reload(); await section().getByText("Setup progress is unavailable.", { exact: false }).waitFor();
    assert.equal(await section().getByText("Complete", { exact: true }).count(), 0);
    console.log("PASS: fictional onboarding progress, reload, account isolation and access failure");
  } finally { await browser.close(); }
}
main().catch(err => { console.error(err); process.exitCode = 1; });
