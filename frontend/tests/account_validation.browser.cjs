// Fictional inputs and intercepted APIs only. Run separately for each signup mode.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');

async function main() {
  const base = new URL(process.env.TEST_URL || 'http://127.0.0.1:13001');
  if (base.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(base.hostname) || base.username || base.password) throw new Error('A local frontend is required.');
  const invited = process.env.TEST_INVITE_ONLY === 'true';
  const api = invited ? base.origin : 'http://127.0.0.1:18081';
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH || '/usr/bin/chromium', args:['--no-sandbox']});
  const page = await browser.newPage({viewport:{width:1280,height:900}});
  let submissions = 0;
  await page.route('**/*', route => {
    const req = route.request();
    return new URL(req.url()).origin === base.origin && !['fetch','xhr'].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(`${api}/**`, async route => {
    const req = route.request(), pathname = new URL(req.url()).pathname;
    if (api === base.origin && !['fetch','xhr'].includes(req.resourceType())) return route.continue();
    if (req.method() === 'OPTIONS') return route.fulfill({status:204,headers:{'access-control-allow-origin':'*','access-control-allow-methods':'POST,OPTIONS','access-control-allow-headers':'content-type'}});
    if (!['/signup','/recruiter-access-requests'].includes(pathname)) return route.abort();
    submissions++;
    if (pathname === '/signup') assert.deepEqual(req.postDataJSON(), {email:'fictional@example.test',password:'fictional-passphrase-123'});
    else assert.deepEqual(req.postDataJSON(), {full_name:'Fictional Recruiter',work_email:'fictional@example.test',company_name:'Fictional Company',organisation_type:'Agency'});
    await new Promise(resolve => setTimeout(resolve, 150));
    if (!invited && submissions === 1) return route.fulfill({status:503,contentType:'application/json',headers:{'access-control-allow-origin':'*'},body:JSON.stringify({detail:'Signup temporarily unavailable.'})});
    return route.fulfill({status:202,contentType:'application/json',headers:{'access-control-allow-origin':'*'},body:JSON.stringify({status:'accepted'})});
  });
  try {
    await page.goto(new URL('/signup',base).href);
    await page.getByRole('button',{name:'Create account'}).waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll('button')].some(button => button.textContent.includes('Create account') && !button.disabled));
    if (process.env.SCREENSHOT_DIR) {
      fs.mkdirSync(process.env.SCREENSHOT_DIR,{recursive:true});
      // The Next development indicator is not part of the product interface.
      await page.addStyleTag({content:'nextjs-portal { display: none !important; }'});
      await page.screenshot({path:path.join(process.env.SCREENSHOT_DIR,`${invited?'invitation':'signup'}-desktop.png`),fullPage:true});
      await page.setViewportSize({width:390,height:844});
      await page.screenshot({path:path.join(process.env.SCREENSHOT_DIR,`${invited?'invitation':'signup'}-mobile.png`),fullPage:true});
    }
    for (const width of [320,390,768,1024,1280]) {
      await page.setViewportSize({width,height:900});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true,`no horizontal overflow at ${width}px`);
    }
    await page.setViewportSize({width:1280,height:900});
    await page.getByRole('button',{name:'Create account'}).click();
    const first = invited ? page.getByLabel('Invitation link') : page.getByLabel('Email');
    assert.equal(await first.getAttribute('aria-invalid'),'true');
    assert.equal(await first.evaluate(el => document.activeElement === el),true);
    await page.getByText(invited ? 'Enter your full personal invitation link.' : 'Enter your email address.').waitFor();
    await page.getByText('Use at least 15 characters for your password.').waitFor();
    assert.equal(submissions,0);
    const password = page.getByLabel('Create password');
    await password.fill('fictional-passphrase-123');
    await page.getByRole('button',{name:'Show password'}).focus();
    await page.keyboard.press('Space');
    assert.equal(await password.getAttribute('type'),'text');
    assert.equal(await page.getByRole('button',{name:'Hide password'}).getAttribute('aria-pressed'),'true');
    await page.keyboard.press('Space');
    assert.equal(await password.getAttribute('type'),'password');
    if (invited) {
      await page.getByLabel('Invitation link').fill('https://example.test/invalid');
      await page.getByRole('button',{name:'Create account'}).click();
      await page.getByText('Enter your full personal invitation link.').waitFor();
      assert.equal(submissions,0);
      await page.getByRole('button',{name:'Request recruiter access'}).click();
      await page.getByRole('button',{name:'Submit request'}).click();
      await page.getByText('Enter your full name.').waitFor();
      await page.getByText('Enter your email address.').waitFor();
      assert.equal(await page.getByLabel('Full name').getAttribute('aria-invalid'),'true');
      await page.getByLabel('Full name').fill('Fictional Recruiter');
      await page.getByLabel('Work email').fill('fictional@example.test');
      await page.getByLabel('Company name').fill('Fictional Company');
      await page.getByLabel('Organisation type').fill('Agency');
      await page.getByRole('button',{name:'Submit request'}).click();
      await page.getByRole('button',{name:'Sending…'}).waitFor();
      await page.getByRole('status').getByText('Your request was received for review.',{exact:false}).waitFor();
    } else {
      await page.getByLabel('Email').fill('wrong@domain');
      await page.getByRole('button',{name:'Create account'}).click();
      await page.getByText('Enter a valid email address.').waitFor();
      assert.equal(submissions,0);
      await page.getByLabel('Email').fill('fictional@example.test');
      await page.getByRole('button',{name:'Create account'}).click();
      await page.getByRole('button',{name:/Please wait/}).waitFor();
      await page.getByRole('alert').getByText('Signup temporarily unavailable.').waitFor();
      assert.equal(await page.getByLabel('Email').inputValue(),'fictional@example.test');
      await page.getByRole('button',{name:'Create account'}).click();
      await page.getByRole('status').getByText('If this address can be registered',{exact:false}).waitFor();
    }
    assert.equal(submissions,invited ? 1 : 2);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('session')),null);
    assert.equal(await page.getByRole('link',{name:'Log in'}).last().getAttribute('href'),'/login');
    console.log(`PASS: ${invited?'invitation-only':'direct'} signup validation, keyboard toggle and fictional submission`);
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode=1; });
