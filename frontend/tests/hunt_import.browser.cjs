// Fictional browser workflow. All API requests are intercepted; no real service.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002", OWNER = "10000000-0000-4000-8000-000000000004";
const root = `/clients/${CLIENT}/jobs/${JOB}/hunt`, rows = Array.from({length:50}, (_, i) => ({source_url:`https://www.linkedin.com/in/fictional-${i}/`, source_title:`Fictional ${i}`}));

async function main() {
  const base = new URL(process.env.TEST_URL || "http://127.0.0.1:13000");
  if (base.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(base.hostname) || base.username || base.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH || "/usr/bin/chromium", args:["--no-sandbox"]});
  const page = await browser.newPage({viewport:{width:320, height:720}}); page.setDefaultTimeout(10000);
  let savedRequest, attempts = 0, deny = false, recovery = null, recoveryAttempts = 0;
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === base.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({status:204, headers:{"access-control-allow-origin":"*", "access-control-allow-methods":"GET,POST,OPTIONS", "access-control-allow-headers":"authorization,content-type"}});
    assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    let data, status = 200;
    if (path === "/clients") data = [{id:CLIENT,name:"Fictional Studio"}];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Fictional Engineer",location:"Dubai",status:"Active",competency_framework:{competencies:[{name:"Python",description:"Programming",weight:100}]},competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:{questions:[{competency_name:"Python",question:"Describe a project.",evaluation_guidance:"Look for examples."}]},screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER}];
    else if (path.endsWith("/application-link")) { status = 404; data = {}; }
    else if (path === root + "/import/preview") {
      assert.equal(req.headers()["content-type"], "application/octet-stream");
      if (deny) { status = 403; data = {detail:"Denied"}; } else data = {items:rows};
    } else if (path === root + "/import/commit") {
      const body = req.postDataJSON(); assert.equal(body.items.length, 49);
      if (!savedRequest) savedRequest = body; else assert.deepEqual(body, savedRequest);
      if (++attempts === 1) return route.abort("failed");
      if (attempts === 2) return route.fulfill({status:503,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify({detail:"Unavailable"})});
      data = {request_id:body.request_id, created:48, duplicates:1};
    } else if (path === root + "/import/recovery" && req.method() === "POST") {
      const body=req.postDataJSON(); assert.equal(body.items.length,2);
      recovery={request_id:body.request_id,created_at:"2026-12-25T00:00:00Z",items:body.items.map((item,i)=>({...item,ordinal:i+1,status:"pending",candidate_id:null,attempt:0,error_code:null}))}; data=recovery;
    } else if (path === root + "/import/recovery" && req.method() === "GET") data={batches:recovery?[recovery]:[],has_more:false};
    else if (recovery && path.startsWith(root + "/import/recovery/" + recovery.request_id + "/items/")) {
      const ordinal=Number(path.split("/").pop()),body=req.postDataJSON(),item=recovery.items[ordinal-1];
      assert.equal(body.expected_attempt,item.attempt);item.attempt++;
      if(ordinal===1){item.status="successful";item.candidate_id="20000000-0000-4000-8000-000000000030";recoveryAttempts++;return route.abort("failed");}
      if(item.attempt===1){item.status="failed";item.error_code="invalid_profile";}
      else{item.status="duplicate";item.error_code=null;item.candidate_id="20000000-0000-4000-8000-000000000031";}
      data=recovery;
    } else if (path === root + "/import/history") data = {events:[{request_id:savedRequest.request_id,actor_id:OWNER,created_count:48,duplicate_count:1,created_at:"2026-12-25T00:00:00Z"}]};
    else if (savedRequest && path === root + "/import/history/" + savedRequest.request_id + "/items") data = {available:true,items:Array.from({length:49},(_,i)=>({candidate_id:`20000000-0000-4000-8000-${String(i).padStart(12,"0")}`,created:i<48}))};
    else if (path === root + "/candidates") {
      const item = recovery?.items.find(value => value.status === "successful");
      data = {candidates:item ? [{id:item.candidate_id,job_id:JOB,source_url:item.source_url,source_title:item.source_title,source_provider:"recruiter_submitted",status:"Hunted",linked_application_id:null,link_revision:0,created_by:OWNER,created_at:"2026-12-25T00:00:00Z"}] : [],has_more:false};
    }
    else {status = 404; data = {};}
    return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)});
  });
  try {
    await page.goto(base.href, {waitUntil:"domcontentloaded"});
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", base).href, {waitUntil:"domcontentloaded"});
    await page.getByText("View requisition details").click();
    const panel = page.getByRole("region", {name:"Import HUNT candidates"});
    await panel.getByText("Import HUNT candidates (isolated development)").waitFor();
    await panel.getByLabel("Candidate file").setInputFiles({name:"fictional.csv",mimeType:"text/csv",buffer:Buffer.from("source_url,source_title\nfictional,fictional")});
    await panel.getByRole("button", {name:"Preview candidates"}).click();
    await panel.getByRole("heading", {name:"Review profiles"}).waitFor();
    assert.equal(await panel.locator('input[type="checkbox"]').count(), 50);
    await panel.getByRole("button",{name:"Select first 10 rows"}).click();
    await panel.getByText("10 of 50 rows selected.").waitFor();
    await panel.getByRole("button",{name:"Select first 25 rows"}).click();
    await panel.getByText("25 of 50 rows selected.").waitFor();
    await panel.getByRole("button",{name:"Select all rows"}).click();
    await panel.getByText("50 of 50 rows selected.").waitFor();
    await panel.getByLabel("Fictional 49", {exact:true}).uncheck();
    await panel.getByRole("button", {name:"Import selected profiles"}).click();
    await panel.getByRole("alert").getByText("Import outcome could not be confirmed.", {exact:false}).waitFor();
    assert.equal(await panel.getByLabel("Candidate file").isDisabled(), true);
    await panel.getByRole("button", {name:"Retry same import"}).click();
    await panel.getByRole("alert").getByText("Import outcome could not be confirmed.", {exact:false}).waitFor();
    await panel.getByRole("button", {name:"Retry same import"}).click();
    await panel.getByText("Import completed: 48 saved, 1 already present in this job.").waitFor();
    assert.equal(attempts, 3);
    await panel.getByRole("button", {name:"Load import audit history"}).click();
    await panel.getByText(savedRequest.request_id, {exact:false}).waitFor();
    await panel.getByRole("button", {name:"View candidate outcomes"}).click();
    const outcomes=panel.getByRole("region",{name:"Import candidate outcomes"});
    await outcomes.getByText("Candidate 20000000-0000-4000-8000-000000000000: saved").waitFor();
    await outcomes.getByText("Candidate 20000000-0000-4000-8000-000000000048: already present").waitFor();
    await panel.getByLabel("Candidate file").setInputFiles({name:"fictional.csv",mimeType:"text/csv",buffer:Buffer.from("fictional")});
    await panel.getByRole("button",{name:"Preview candidates"}).click();
    for(let i=2;i<50;i++) await panel.getByLabel(`Fictional ${i}`,{exact:true}).uncheck();
    await panel.getByRole("button",{name:"Start recoverable import"}).click();
    await panel.getByText("Import saved.",{exact:false}).waitFor();
    await panel.getByRole("button",{name:"Continue pending profiles"}).click();
    await panel.getByText("Processing could not be confirmed.",{exact:false}).waitFor();
    await page.reload();await page.getByText("View requisition details").click();
    const resumed=page.getByRole("region",{name:"Import HUNT candidates"});
    await resumed.getByRole("button",{name:"Load recoverable imports"}).click();
    await resumed.getByText("Fictional 0: successful").waitFor();
    const savedProfile = page.getByRole("group", {name:"Saved profile"});
    await savedProfile.getByRole("link", {name:"Fictional 0"}).waitFor();
    const comparison = page.getByRole("region", {name:"Candidate comparison"});
    await comparison.getByRole("button", {name:"Load saved HUNT profiles"}).click();
    await comparison.getByLabel("Fictional 0 (unverified profile title)").check();
    await resumed.getByRole("button",{name:"Continue pending profiles"}).click();
    await resumed.getByText("Fictional 1: failed",{exact:false}).waitFor();
    await resumed.getByRole("button",{name:"Retry failed profiles"}).click();
    await resumed.getByText("Fictional 1: duplicate").waitFor();assert.equal(recoveryAttempts,1);
    deny = true;
    await panel.getByLabel("Candidate file").setInputFiles({name:"fictional.xlsx",mimeType:"application/octet-stream",buffer:Buffer.from("fictional")});
    await panel.getByRole("button", {name:"Preview candidates"}).click();
    await page.getByRole("alert").filter({hasText:"Candidate access is unavailable"}).first().waitFor();
    assert.equal(await panel.getByRole("heading", {name:"Review profiles"}).count(), 0);
    assert.equal(await panel.getByRole("heading", {name:"Import audit history"}).count(), 0);
    assert.equal(await panel.getByRole("region", {name:"Recoverable imports"}).count(), 0);
    console.log("PASS: fictional atomic import, recovery after reload, failed-item retry, audit and denial");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
