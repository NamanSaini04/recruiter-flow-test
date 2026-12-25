// Invitation-only signup is exercised with fictional responses and no external traffic.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

async function main() {
  const base = new URL(process.env.TEST_URL || 'http://127.0.0.1:13002');
  if (base.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(base.hostname) || base.username || base.password) throw new Error('A local frontend is required.');
  for (const path of ['/', '/signup', '/login']) {
    if (!(await fetch(new URL(path, base))).ok) throw new Error('Local frontend is unavailable.');
  }
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  const proof = 'fictional-invitation-proof-123456789';
  const setupToken = 'fictional-setup-token-123456789';
  const calls = [];
  await page.route('**/*', route => {
    const req = route.request();
    return new URL(req.url()).origin === base.origin && !['fetch', 'xhr'].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(new RegExp(`^http://(?:127\\.0\\.0\\.1|localhost):${base.port}/invitation/(?:accept|password|login)$`), async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    assert.equal(req.method(), 'POST');
    calls.push(path);
    let status = 200, result;
    if (path.endsWith('/accept')) {
      assert.deepEqual(req.postDataJSON(), { token_hash: proof });
      result = { setup_token: setupToken, email: 'fictional@example.test' };
    } else if (path.endsWith('/password')) {
      assert.equal(req.headers().authorization, `Bearer ${setupToken}`);
      assert.deepEqual(req.postDataJSON(), { password: 'fictional-passphrase-123' });
      result = { email: 'fictional@example.test' };
    } else {
      status = 401;
      result = { detail: 'Fictional sign-in unavailable.' };
    }
    return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(result) });
  });
  try {
    await page.goto(base.href);
    const paths = page.getByRole('region', { name: 'Choose your path' });
    assert.equal(await paths.getByRole('link', { name: 'Interviewer workspace' }).count(), 0);
    assert.equal(await paths.getByRole('link', { name: 'Hiring manager workspace' }).count(), 0);
    assert.equal(await paths.getByText('Currently unavailable.').count(), 2);
    await page.goto(new URL(`/signup#invite=${proof}&invite=${proof}`, base).href);
    await page.getByRole('alert').getByText('This invitation link is invalid or incomplete.', { exact: false }).waitFor();
    assert.equal(new URL(page.url()).hash, '', 'Invalid invitation proof must be removed from the URL.');
    assert.equal(calls.length, 0, 'Ambiguous invitation must not be submitted.');
    await page.goto(new URL(`/signup#invite=${proof}`, base).href);
    await page.getByText('Your invitation is ready.', { exact: false }).waitFor();
    assert.equal(new URL(page.url()).hash, '');
    await page.goto(new URL(`/invitation#invite=${proof}`, base).href);
    await page.getByText('Your invitation is ready.', { exact: false }).waitFor();
    assert.equal(new URL(page.url()).hash, '', 'Invitation proof must be removed from the URL.');
    assert.equal(await page.getByLabel('Email').count(), 0);
    await page.getByLabel('Create password').fill('fictional-passphrase-123');
    await page.getByRole('button', { name: /Create account/ }).click();
    await page.waitForURL('**/login?created=1');
    assert.deepEqual(calls, ['/invitation/accept', '/invitation/password', '/invitation/login']);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('recruiter-invite-setup')), null);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('session')), null);
    await page.getByText('Password saved. Log in to continue.').waitFor();
    console.log('PASS: fictional invitation-only sign-up, URL cleanup and interrupted sign-in');
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
