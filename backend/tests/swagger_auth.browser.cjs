// Fictional local demo only. No real identities, providers or remote requests.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

async function main() {
  const base = new URL(process.env.TEST_URL || 'http://127.0.0.1:18321');
  if (base.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(base.hostname) || base.username || base.password) {
    throw new Error('The browser test requires a loopback-only demo API.');
  }
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox']});
  const page = await browser.newPage();
  const external = [];
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === base.origin) return route.continue();
    external.push(url.origin);
    return route.abort();
  });
  try {
    const documentResponse = await page.goto(new URL('/docs', base).href, {waitUntil: 'networkidle'});
    const policy = documentResponse.headers()['content-security-policy'] || '';
    const directives = policy.split(';').map(value => value.trim());
    assert.ok(directives.includes("script-src 'self'"));
    assert.ok(directives.includes("connect-src 'self'"));
    assert.ok(directives.includes("default-src 'none'"));
    await page.locator('.swagger-ui').waitFor();
    const token = await page.evaluate(async () => {
      const response = await fetch('./session', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({email: 'demo@example.test', password: 'fictional-swagger-password'}),
      });
      if (!response.ok) throw new Error('Fictional sign-in failed');
      return (await response.json()).access_token;
    });
    assert.ok(typeof token === 'string' && token.length > 0);
    await page.getByRole('button', {name: 'Authorize', exact: true}).first().click();
    const recruiter = page.locator('.auth-container').filter({hasText: 'RecruiterJWT'});
    await recruiter.locator('input').fill(token);
    await recruiter.getByRole('button', {name: 'Apply credentials', exact: true}).click();
    await recruiter.getByRole('button', {name: 'Close', exact: true}).click();
    const operation = page.locator('.opblock').filter({has: page.locator('.opblock-summary-path[data-path="/clients"]')}).filter({has: page.locator('.opblock-summary-method', {hasText: 'GET'})});
    await operation.locator('.opblock-summary-control').click();
    await operation.getByRole('button', {name: 'Try it out'}).click();
    const responsePromise = page.waitForResponse(response => new URL(response.url()).pathname === '/clients');
    await operation.getByRole('button', {name: 'Execute'}).click();
    const response = await responsePromise;
    assert.equal(response.status(), 200);
    assert.equal(response.request().headers()['authorization'], 'Bearer ' + token);
    const persisted = await page.evaluate(value => [localStorage, sessionStorage].some(storage =>
      Object.values(storage).some(item => String(item).includes(value))), token);
    assert.equal(persisted, false, 'JWT must not be persisted in browser storage');
    await page.reload({waitUntil: 'networkidle'});
    await page.getByRole('button', {name: 'Authorize', exact: true}).first().click();
    assert.equal(await page.locator('.auth-container').filter({hasText: 'RecruiterJWT'}).locator('input').inputValue(), '');
    assert.deepEqual(external, [], 'Swagger must not request remote scripts, CSS, fonts or validators');
    console.log('PASS: local Swagger renders, uses a fictional JWT, does not persist it and makes no external requests');
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
