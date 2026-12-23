// Fictional recovery flow with all API calls intercepted; never contacts Supabase.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const proof = "synthetic-recovery-proof-" + "x".repeat(40);
  const password = "synthetic-password-12345";
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage();
  page.setDefaultTimeout(10000);
  let used = false, revoked = true, requests = 0, resetRequests = 0;
  const paths = [];
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    paths.push(path);
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "POST,OPTIONS", "access-control-allow-headers": "content-type" } });
    let status = 404, data = {};
    if (path === "/password-recovery/request") { requests++; status = 202; data = { status: "accepted" }; }
    if (path === "/password-recovery/reset") {
      resetRequests++;
      const body = req.postDataJSON();
      assert.equal(body.token_hash, proof); assert.equal(body.password, password);
      if (used) { status = 410; data = { detail: "Invalid link" }; }
      else { used = true; status = 200; data = { status: "updated", sessions_revoked: revoked }; }
    }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) });
  });
  try {
    await page.goto(new URL("/login", url).href);
    await page.getByRole("link", { name: "Forgot password?" }).click();
    await page.getByLabel("Email").fill("fictional@example.com");
    await page.getByRole("button", { name: "Send recovery link" }).click();
    await page.getByText("If an account exists", { exact: false }).waitFor();
    assert.equal(requests, 1);
    const resetUrl = new URL(`/reset-password#token_hash=${proof}&type=recovery`, url).href;
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-existing-session"));
    await page.goto(resetUrl);
    await page.getByLabel("New password", { exact: true }).fill(password);
    assert.equal(new URL(page.url()).hash, "");
    await page.getByLabel("Confirm password").fill("different-password-12345");
    await page.getByRole("button", { name: "Save password" }).click();
    await page.getByText("Passwords do not match.").waitFor();
    assert.equal(resetRequests, 0);
    await page.getByLabel("Confirm password").fill(password);
    await page.getByRole("button", { name: "Save password" }).click();
    await page.getByText("Password updated. Sign in again.", { exact: false }).waitFor();
    assert.equal(resetRequests, 1);
    const stored = await page.evaluate(() => JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage }, url: location.href }));
    assert.ok(!stored.includes(proof) && !stored.includes(password));
    assert.ok(!stored.includes("fictional-existing-session"));
    await page.goto(new URL("/login", url).href);
    await page.goto(resetUrl);
    await page.getByLabel("New password", { exact: true }).fill(password);
    await page.getByLabel("Confirm password").fill(password);
    await page.getByRole("button", { name: "Save password" }).click();
    await page.getByText("already used", { exact: false }).waitFor();
    used = false; revoked = false;
    await page.goto(new URL("/login", url).href);
    await page.goto(resetUrl);
    await page.getByLabel("New password", { exact: true }).fill(password);
    await page.getByLabel("Confirm password").fill(password);
    await page.getByRole("button", { name: "Save password" }).click();
    await page.getByText("signing out other sessions could not be confirmed", { exact: false }).waitFor();
    await page.goto(new URL("/login", url).href);
    await page.goto(new URL("/reset-password#type=recovery&token_hash=bad", url).href);
    await page.getByText("already used", { exact: false }).waitFor();
    assert.equal(resetRequests, 3);
    const noJs = await browser.newContext({ javaScriptEnabled: false });
    try {
      const staticPage = await noJs.newPage();
      await staticPage.goto(new URL("/forgot-password", url).href);
      assert.equal(await staticPage.locator("form").getAttribute("method"), "post");
      assert.equal(await staticPage.getByRole("button", { name: "Send recovery link" }).isDisabled(), true);
    } finally { await noJs.close(); }
    console.log("PASS fictional mocked recovery, invalid/reused links, revocation failure and pre-hydration guard");
  } catch (error) {
    console.error("Mocked paths:", paths, "Page text:", (await page.locator("body").innerText()).slice(0, 1000));
    throw error;
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
