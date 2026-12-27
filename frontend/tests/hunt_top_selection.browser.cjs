// Fictional UI/API flow; all non-frontend requests are intercepted or blocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002", OWNER = "10000000-0000-4000-8000-000000000004";
const root = `/clients/${CLIENT}/jobs/${JOB}/hunt`;
const profiles = Array.from({length:100}, (_, index) => ({source_url:`https://www.linkedin.com/in/fictional-${index}/`,source_title:`Fictional profile ${index}`,source_provider:"serper"}));

async function main() {
  const base = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (base.protocol !== "http:" || !["localhost","127.0.0.1"].includes(base.hostname) || base.username || base.password) throw Error("Loopback frontend required.");
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH || "/usr/bin/chromium",args:["--no-sandbox"]});
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  const saved = new Map(); let calls = 0, lost = false, deny = false, holdSave = false, releaseSave, releaseUpload, markSave, markUpload;
  const saveHeld = new Promise(resolve => {markSave=resolve;});
  const uploadHeld = new Promise(resolve => {markUpload=resolve;});
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === base.origin && !["fetch","xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
    assert.equal(req.headers().authorization,"Bearer fictional-recruiter-token");
    let data, status = 200;
    if (path === "/clients") data = [{id:CLIENT,name:"Fictional studio"}];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Fictional Engineer",location:"Dubai",status:"Active",competency_framework:{competencies:[{name:"Python",description:"Programming",weight:100}]},competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:{questions:[{competency_name:"Python",question:"Describe a project.",evaluation_guidance:"Review evidence."}]},screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER}];
    else if (path === `/clients/${CLIENT}/jd-text` && req.method() === "POST") { markUpload(); await new Promise(resolve => {releaseUpload=resolve;}); data={text:""}; }
    else if (path.endsWith("/application-link")) {status=404; data={};}
    else if (path === root + "/search") {
      const limit=req.postDataJSON().limit;
      assert.ok([10,100].includes(limit));
      data={results:limit === 10 ? profiles.slice(0,3) : profiles,requested_limit:limit};
    }
    else if (path === root + "/candidates" && req.method() === "POST") {
      calls++;
      if (deny) {status=403; data={detail:"Denied"};}
      else {
        const body=req.postDataJSON(), index=profiles.findIndex(item=>item.source_url === body.source_url);
        assert.ok(index >= 0); assert.deepEqual(body,{source_url:profiles[index].source_url,source_title:profiles[index].source_title});
        const exists=saved.has(body.source_url);
        const candidate={...body,id:`20000000-0000-4000-8000-${String(index).padStart(12,"0")}`,job_id:JOB,source_provider:"recruiter_submitted",status:"Hunted",linked_application_id:null,link_revision:0,created_by:OWNER,created_at:"2026-12-25T00:00:00Z"};
        saved.set(body.source_url,candidate);
        if (index === 2 && !lost) {lost=true; return route.abort("failed");}
        if (holdSave) {markSave(); await new Promise(resolve => {releaseSave=resolve;}); holdSave=false;}
        data={candidate:saved.get(body.source_url),created:!exists};
      }
    } else if (path === root + "/candidates") data={candidates:[...saved.values()].slice(0,25),has_more:saved.size>25};
    else {status=404;data={};}
    return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)});
  });
  try {
    await page.goto(base.href,{waitUntil:"domcontentloaded"});
    await page.evaluate(()=>sessionStorage.setItem("session","fictional-recruiter-token"));
    await page.goto(new URL("/workspace",base).href,{waitUntil:"domcontentloaded"});
    await page.getByText("View requisition details").click();
    const hunt=page.getByRole("region",{name:"HUNT candidates"});
    await hunt.getByLabel("Job title").fill("Fictional Engineer");
    await hunt.getByRole("button",{name:"Search profiles"}).click();
    await hunt.getByText("0 of 3 returned profiles selected.").waitFor();
    assert.equal(await hunt.getByRole("button",{name:"Select first 10",exact:true}).isDisabled(),true);
    await hunt.getByRole("button",{name:"Select all returned"}).click();
    await hunt.getByText("3 of 3 returned profiles selected.").waitFor();
    await hunt.getByLabel("Maximum results").selectOption("100");
    await hunt.getByRole("button",{name:"Search profiles"}).click();
    await hunt.getByText("Provider order is not a verified ranking or assessment.",{exact:false}).waitFor();
    await hunt.getByText("This is not an import batch and does not create an import receipt.",{exact:false}).waitFor();
    for (const count of [10,25,50,100]) {
      await hunt.getByRole("button",{name:`Select first ${count}`,exact:true}).click();
      await hunt.getByText(`${count} of 100 returned profiles selected.`).waitFor();
    }
    await hunt.getByRole("button",{name:"Select first 10",exact:true}).click();
    await hunt.getByLabel("Select Fictional profile 0",{exact:true}).uncheck();
    await hunt.getByText("9 of 100 returned profiles selected.").waitFor();
    await hunt.getByLabel("Select Fictional profile 0",{exact:true}).check();
    await hunt.getByRole("button",{name:"Save selected profiles"}).click();
    await hunt.getByRole("alert").getByText("Some profiles may have been saved.",{exact:false}).waitFor();
    await hunt.getByRole("status").getByText("2 of 10 save responses confirmed.").waitFor();
    assert.equal(saved.size,3); assert.equal(calls,3);
    await hunt.getByRole("button",{name:"Load saved HUNT candidates"}).click();
    await hunt.getByText("Showing 3 of 3 saved profiles",{exact:false}).waitFor();
    await hunt.getByRole("button",{name:"Save selected profiles"}).click();
    await hunt.getByText("Selected profiles processed: 7 saved, 3 already present.",{exact:false}).waitFor();
    assert.equal(saved.size,10); assert.equal(calls,13);
    await hunt.getByRole("button",{name:"Select first 10",exact:true}).click();
    holdSave=true;
    await hunt.getByRole("button",{name:"Save selected profiles"}).click();
    await saveHeld;
    const upload=page.locator('#job-form input[type="file"]');
    await upload.setInputFiles({name:"fictional.pdf",mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nfictional fixture\n%%EOF")});
    await uploadHeld;
    await hunt.getByRole("alert").getByText("Saving was interrupted.",{exact:false}).waitFor();
    releaseSave();
    await page.waitForTimeout(250);
    assert.equal(calls,14,"Disabling the workspace must stop the remaining batch");
    releaseUpload();
    await page.waitForFunction(() => !document.querySelector('#job-form input[type="file"]').disabled);
    await hunt.getByRole("alert").getByText("Saving was interrupted.",{exact:false}).waitFor();
    await hunt.getByRole("button",{name:"Search profiles"}).click();
    await hunt.getByRole("button",{name:"Select first 10",exact:true}).click();
    deny=true; await hunt.getByRole("button",{name:"Save selected profiles"}).click();
    await hunt.getByRole("alert").getByText("Candidate access is unavailable",{exact:false}).waitFor();
    assert.equal(calls,15); assert.equal(await hunt.getByRole("heading",{name:"Search results"}).count(),0);
    console.log("PASS: fictional first-N selection, partial save recovery, deduplication and access denial");
  } finally { await browser.close(); }
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
