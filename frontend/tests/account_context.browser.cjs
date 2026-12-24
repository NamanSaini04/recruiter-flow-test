// All API traffic is intercepted. This test uses only fictional credentials.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

async function main() {
  const base = new URL(process.env.TEST_URL || 'http://127.0.0.1:13001');
  if (base.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(base.hostname) || base.username || base.password) {
    throw new Error('A local frontend is required.');
  }
  // Compile development routes before opening a browser; Next can otherwise
  // hot-reload and interrupt the first navigation between pages.
  for (const path of ['/', '/signup']) {
    if (!(await fetch(new URL(path, base))).ok) throw new Error('Local frontend is unavailable.');
  }
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  let requests = 0;
  await page.route('**/*', route => {
    const request = route.request();
    return new URL(request.url()).origin === base.origin && !['fetch', 'xhr'].includes(request.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18081\//, async route => {
    const request = route.request();
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: { 'access-control-allow-origin': '*', 'access-control-allow-methods': 'POST,OPTIONS', 'access-control-allow-headers': 'content-type' } });
    assert.equal(new URL(request.url()).pathname, '/signup');
    assert.equal(request.method(), 'POST');
    const payload = request.postDataJSON();
    assert.deepEqual(Object.keys(payload).sort(), ['email', 'password']);
    assert.equal(payload.email, 'fictional@example.test');
    assert.equal(payload.password, 'fictional-passphrase-123');
    requests++;
    return route.fulfill({ status: 202, contentType: 'application/json', headers: { 'access-control-allow-origin': '*' }, body: JSON.stringify({ status: 'accepted' }) });
  });
  try {
    await page.goto(base.href);
    const paths = page.getByRole('region', { name: 'Choose your path' });
    assert.equal(await paths.getByRole('link', { name: 'Recruiter log in' }).getAttribute('href'), '/login');
    assert.equal(await paths.getByRole('link', { name: 'Interviewer workspace' }).count(), 0);
    assert.equal(await paths.getByRole('link', { name: 'Hiring manager workspace' }).count(), 0);
    assert.equal(await paths.getByText('Currently unavailable.').count(), 2);
    await paths.getByText('Open the job or assessment link provided by your recruiter.').waitFor();
    await page.goto(new URL('/signup', base).href);
    await page.getByRole('region', { name: 'Recruiter account steps' }).getByText('Request a recruiter account with your email.').waitFor();
    await page.getByLabel('Email').fill('fictional@example.test');
    await page.getByLabel('Create password').fill('fictional-passphrase-123');
    await page.getByRole('button', { name: /Create account/ }).click();
    await page.getByRole('status').getByText('If this address can be registered', { exact: false }).waitFor();
    assert.equal(requests, 1);
    assert.equal(await page.getByLabel('Email').count(), 0);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('session')), null);
    console.log('PASS: fictional contextual recruiter sign-up and separate access paths');
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
