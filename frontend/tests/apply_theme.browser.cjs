// Fictional candidates and intercepted API responses only; no live service.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const TOKEN = '10000000-0000-4000-8000-000000000004';

async function main() {
  const base = new URL(process.env.TEST_URL || 'http://127.0.0.1:13331');
  if (base.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(base.hostname) || base.username || base.password) throw new Error('A loopback-only frontend is required.');
  if (!(await fetch(new URL('/apply', base))).ok) throw new Error('Local frontend unavailable.');
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 320, height: 720}});
  page.setDefaultTimeout(10000);
  let release, started, submitted = false, failSubmission = false, emptyTerms = false;
  const held = new Promise(resolve => { release = resolve; });
  const requested = new Promise(resolve => { started = resolve; });
  await page.route('**/*', route => {
    const req = route.request();
    return new URL(req.url()).origin === base.origin && !['fetch', 'xhr'].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18082\//, async route => {
    const req = route.request();
    assert.equal(req.headers().authorization, undefined, 'Public applications must not carry recruiter tokens.');
    const path = new URL(req.url()).pathname;
    if (req.method() === 'OPTIONS') return route.fulfill({status: 204, headers: {'access-control-allow-origin': '*', 'access-control-allow-methods': 'GET,POST,OPTIONS', 'access-control-allow-headers': 'content-type'}});
    if (path === `/public/requisitions/${TOKEN}` && req.method() === 'GET') {
      started(); await held;
      return route.fulfill({status: 200, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify({title: 'Fictional Engineer', location: 'Fictional City', job_description: 'Fictional role description.', questions: [{question_id: 1, question: 'Describe a fictional project.'}]})});
    }
    if (path === `/public/requisitions/${TOKEN}/applications` && req.method() === 'POST') {
      const body = await new Response(req.postDataBuffer(), {headers: {'content-type': req.headers()['content-type']}}).formData();
      assert.equal(body.get('cv').name, (failSubmission || emptyTerms) ? 'fictional.docx' : 'fictional.pdf');
      assert.equal(body.get('cv').type, (failSubmission || emptyTerms) ? 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' : 'application/pdf');
      assert.equal(body.get('current_salary'), (failSubmission || emptyTerms) ? null : '0.00');
      assert.equal(body.get('expected_salary'), emptyTerms ? null : failSubmission ? '1000' : '12500.50');
      assert.equal(body.get('salary_currency'), emptyTerms ? null : failSubmission ? 'USD' : 'AED');
      assert.equal(body.get('salary_period'), emptyTerms ? null : failSubmission ? 'annual' : 'monthly');
      assert.equal(body.get('notice_period_days'), emptyTerms ? null : failSubmission ? '0' : '30');
      assert.equal(body.get('mobile_number'), (failSubmission || emptyTerms) ? null : '+971 50 123 4567');
      assert.equal(body.get('current_location'), (failSubmission || emptyTerms) ? null : 'Fictional City');
      assert.equal(body.get('linkedin_url'), (failSubmission || emptyTerms) ? null : 'https://www.linkedin.com/in/fictional-engineer/');
      assert.equal(body.get('work_status'), (failSubmission || emptyTerms) ? null : 'Available to work');
      submitted = true;
      if (failSubmission) return route.fulfill({status: 503, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify({detail: 'Unavailable'})});
      return route.fulfill({status: 202, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify({status: 'received'})});
    }
    return route.fulfill({status: 404, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify({detail: 'Unavailable'})});
  });
  try {
    await page.addInitScript(() => sessionStorage.setItem('session', 'fictional-recruiter-token'));
    await page.goto(new URL(`/apply?token=${TOKEN}`, base).href);
    await requested;
    await page.getByRole('status').getByText('Loading application...').waitFor();
    const colors = await page.locator('main').evaluate(element => ({bg: getComputedStyle(element).backgroundColor, color: getComputedStyle(element).color}));
    assert.deepEqual(colors, {bg: 'rgb(245, 235, 217)', color: 'rgb(14, 20, 40)'});
    release();
    await page.getByRole('heading', {name: 'Fictional Engineer'}).waitFor();
    await page.getByText('This form does not save drafts.', {exact: false}).waitFor();
    await page.getByText('CV, screening answers, and any contact, work status, salary and notice details will be shared', {exact: false}).waitFor();
    assert.equal(await page.getByLabel('CV (PDF or DOCX)').getAttribute('aria-describedby'), 'cv-size-help');
    assert.equal(await page.locator('#cv-size-help').innerText(), 'Maximum file size: 10 MB. DOCX files with passwords, macros, embedded objects or external links are not supported.');
    await page.getByRole('status').getByText('0 of 1 question answered.').waitFor();
    const screening = page.getByLabel('1. Describe a fictional project.');
    assert.equal(await screening.getAttribute('aria-describedby'), 'answer_help_1');
    const leaveBlocked = () => page.evaluate(() => !window.dispatchEvent(new Event('beforeunload', {cancelable: true})));
    assert.equal(await leaveBlocked(), false, 'An untouched application must not warn on exit.');
    await screening.fill('   ');
    await page.getByRole('status').getByText('0 of 1 question answered.').waitFor();
    assert.equal(await page.locator('#answer_help_1').innerText(), '3 / 3000 characters');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Application should fit a 320px viewport.');
    await page.getByLabel('Full name').fill('Fictional Candidate');
    await page.waitForFunction(() => !window.dispatchEvent(new Event('beforeunload', {cancelable: true})));
    await page.getByLabel('Email address', {exact: true}).fill('fictional@example.test');
    await page.getByLabel('Mobile number (optional)').fill('+971 50 123 4567');
    await page.getByLabel('Current location (optional)').fill('Fictional City');
    await page.getByLabel('LinkedIn profile URL (optional)').fill('https://linkedin.com/in/Fictional-Engineer?tracking=fictional');
    await page.getByLabel('Work status, if relevant (optional)').fill('Available to work');
    await page.getByLabel('Current salary (optional)').fill('0.00');
    await page.getByLabel('Expected salary (optional)').fill('12500.50');
    await page.getByLabel('Salary currency (three-letter code)').fill('aed');
    assert.equal(await page.getByLabel('Salary currency (three-letter code)').inputValue(), 'AED');
    await page.getByLabel('Salary period').selectOption('monthly');
    await page.getByLabel('Notice period in days (optional; 0 if immediately available)').fill('30');
    await page.getByLabel('CV (PDF or DOCX)').setInputFiles({name: 'fictional.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('fictional mocked document')});
    await page.getByLabel('1. Describe a fictional project.').fill('A fictional example.');
    await page.getByRole('status').getByText('1 of 1 question answered.').waitFor();
    assert.equal(await page.locator('#answer_help_1').innerText(), '20 / 3000 characters');
    await page.locator('input[name="privacy_acknowledged"]').check();
    await page.getByLabel('CV (PDF or DOCX)').setInputFiles({name: 'fictional.doc', mimeType: 'application/msword', buffer: Buffer.from('fictional')});
    await page.getByRole('button', {name: 'Submit application'}).click();
    await page.getByRole('alert').getByText('Upload a valid PDF or DOCX CV.').waitFor();
    assert.equal(submitted, false);
    await page.getByLabel('CV (PDF or DOCX)').setInputFiles({name: 'fictional.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\nfictional\n%%EOF')});
    await page.getByRole('button', {name: 'Submit application'}).click();
    await page.getByRole('status').getByRole('heading', {name: 'Application received'}).waitFor();
    await page.waitForFunction(() => document.activeElement?.textContent === 'Application received');
    assert.equal(await leaveBlocked(), false, 'A received application must not warn on exit.');
    assert.equal(submitted, true);
    assert.equal(await page.getByLabel('Full name').count(), 0);
    failSubmission = true;
    await page.goto(new URL(`/apply?token=${TOKEN}`, base).href);
    await page.getByRole('heading', {name: 'Fictional Engineer'}).waitFor();
    await page.getByLabel('Full name').fill('Fictional Candidate');
    await page.getByLabel('Email address', {exact: true}).fill('fictional@example.test');
    await page.getByLabel('Expected salary (optional)').fill('1000');
    await page.getByLabel('Salary currency (three-letter code)').fill('USD');
    await page.getByLabel('Salary period').selectOption('annual');
    await page.getByLabel('Notice period in days (optional; 0 if immediately available)').fill('0');
    await page.getByLabel('CV (PDF or DOCX)').setInputFiles({name: 'fictional.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('fictional mocked document')});
    await page.getByLabel('1. Describe a fictional project.').fill('A fictional example.');
    await page.locator('input[name="privacy_acknowledged"]').check();
    await page.getByRole('button', {name: 'Submit application'}).click();
    await page.getByRole('alert').getByText('Application receipt could not be confirmed.', {exact: false}).waitFor();
    await page.waitForFunction(() => document.activeElement?.getAttribute('role') === 'alert');
    assert.equal(await leaveBlocked(), true, 'A failed application retains its exit warning.');
    assert.equal(await page.getByLabel('Full name').inputValue(), 'Fictional Candidate');
    assert.equal(await page.getByLabel('Expected salary (optional)').inputValue(), '1000');
    assert.equal(await page.getByLabel('Notice period in days (optional; 0 if immediately available)').inputValue(), '0');
    assert.equal(await page.getByLabel('1. Describe a fictional project.').inputValue(), 'A fictional example.');
    assert.equal(await page.getByRole('heading', {name: 'Application received'}).count(), 0);
    page.once('dialog', dialog => dialog.accept());
    failSubmission = false; emptyTerms = true;
    await page.goto(new URL(`/apply?token=${TOKEN}`, base).href);
    await page.getByRole('heading', {name: 'Fictional Engineer'}).waitFor();
    await page.getByLabel('Full name').fill('Fictional Candidate');
    await page.getByLabel('Email address', {exact: true}).fill('fictional@example.test');
    await page.getByLabel('CV (PDF or DOCX)').setInputFiles({name: 'fictional.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('fictional mocked document')});
    await page.getByLabel('1. Describe a fictional project.').fill('A fictional example.');
    await page.locator('input[name="privacy_acknowledged"]').check();
    await page.getByRole('button', {name: 'Submit application'}).click();
    await page.getByRole('status').getByRole('heading', {name: 'Application received'}).waitFor();
    await page.goto(new URL('/apply', base).href);
    await page.getByRole('alert').getByText('This application link is unavailable.').waitFor();
    console.log('PASS: fictional mobile application, scoped theme, status and submission');
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
