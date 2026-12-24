// All API requests are intercepted; only fictional records and mock results are used.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const id = n => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const CLIENT = id(1), JOB = id(2), OWNER = id(3), HUNT = id(4), ITEM = id(5), ASSESSMENT = id(6);
const framework = { competencies: [{ name:"Python",description:"Programming",weight:100 }] };
const questionnaire = { questions:[{competency_name:"Python",question:"Describe a project.",evaluation_guidance:"Look for examples."}] };
const apply = n => ({id:id(100+n),job_id:JOB,candidate_name:`Fictional Applicant ${n}`,candidate_email:"fictional@example.test",status:"Applied",answers:[{question_id:1,answer:"A fictional answer."}]});
const hunt = {id:HUNT,job_id:JOB,source_url:"https://www.linkedin.com/in/fictional-person/",source_title:"Fictional profile",source_provider:"recruiter_submitted",status:"Hunted",linked_application_id:null,link_revision:0,created_by:OWNER,created_at:"2026-12-23T10:00:00Z"};
async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13061");
  if (url.protocol !== "http:" || !["localhost","127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH || "/usr/bin/chromium",args:["--no-sandbox"]});
  const page = await browser.newPage(); page.setDefaultTimeout(10000);
  let created = null, firstAttempt = null, deny = false, failNext = true, unavailable = false;
  await page.route("**/*", route => {
    const req=route.request(); return new URL(req.url()).origin === url.origin && !["fetch","xhr"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req=route.request(), parsed=new URL(req.url()), path=parsed.pathname, root=`/clients/${CLIENT}/jobs/${JOB}`;
    if (req.method() === "OPTIONS") return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
    assert.equal(req.headers().authorization,"Bearer fictional-recruiter-token");
    let data, status=200;
    if (path === "/clients") data=[{id:CLIENT,name:"Fictional Studio"}];
    else if (path === `/clients/${CLIENT}/jobs`) data=[{id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Data Engineer",location:"Dubai",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER}];
    else if (path.endsWith("/application-link")) {data={};status=404;}
    else if (path === root+"/applications") {const offset=Number(parsed.searchParams.get("offset"));data={applications:Array.from({length:25},(_,i)=>apply(offset+i)),has_more:offset<75};}
    else if (path === root+"/hunt/candidates") data={candidates:[hunt],has_more:false};
    else if (path === root+"/bulk-assessments" && req.method() === "GET") {if(deny){data={};status=403;} else if(unavailable){data={};status=503;} else data={jobs:created?[{id:created.id,state:created.state,created_at:"2026-12-24T10:00:00Z"}]:[],has_more:false};}
    else if (path === root+"/bulk-assessments" && req.method() === "POST") {
      const body=req.postDataJSON();
      assert.equal(body.items.length,2);
      assert.deepEqual(body.items,[{kind:"apply",candidate_id:id(100)},{kind:"hunt",candidate_id:HUNT}]);
      if (failNext) {firstAttempt=body;failNext=false;return route.abort("failed");}
      assert.deepEqual(body,firstAttempt);
      created={id:body.batch_id,state:"pending",items:body.items.map((x,i)=>({id:i?ITEM:id(7),...x,state:i?"pending":"completed",started:!i,assessment_id:i?null:id(7)}))};data=created;
    } else if (firstAttempt && path === root+`/bulk-assessments/${firstAttempt.batch_id}/reconcile`) data={id:firstAttempt.batch_id,state:"cancelled",items:[]};
    else if (created && path === root+`/bulk-assessments/${created.id}/cancel`) {created={...created,state:"cancelled",items:created.items.map(x=>x.state==="pending"?{...x,state:"cancelled"}:x)};data=created;}
    else if (created && path === root+`/bulk-assessments/${created.id}`) data=created;
    else {data={};status=404;}
    return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
  });
  try {
    await page.goto(url.href,{waitUntil:"domcontentloaded",timeout:30000});
    await page.evaluate(()=>sessionStorage.setItem("session","fictional-recruiter-token"));
    await page.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});
    await page.getByText("View requisition details").click();
    const panel=page.getByRole("region",{name:"Bulk assessment"});
    await panel.getByText("Mock responses only.",{exact:false}).waitFor();
    await panel.getByRole("button",{name:"Load APPLY candidates"}).click();
    for (let n=0;n<10;n++) await panel.getByLabel(`Fictional Applicant ${n}`,{exact:true}).check();
    assert.equal(await panel.getByLabel("Fictional Applicant 10",{exact:true}).isDisabled(),true);
    await panel.getByLabel("Maximum batch size").selectOption("25");
    for (let n=10;n<25;n++) await panel.getByLabel(`Fictional Applicant ${n}`,{exact:true}).check();
    await panel.getByRole("button",{name:"Next APPLY page"}).click();
    assert.equal(await panel.getByLabel("Fictional Applicant 25",{exact:true}).isDisabled(),true);
    await panel.getByLabel("Maximum batch size").selectOption("50");
    for (let n=25;n<50;n++) await panel.getByLabel(`Fictional Applicant ${n}`,{exact:true}).check();
    await panel.getByRole("button",{name:"Next APPLY page"}).click();
    assert.equal(await panel.getByLabel("Fictional Applicant 50",{exact:true}).isDisabled(),true);
    await panel.getByLabel("Maximum batch size").selectOption("100");
    for (let n=50;n<75;n++) await panel.getByLabel(`Fictional Applicant ${n}`,{exact:true}).check();
    await panel.getByRole("button",{name:"Next APPLY page"}).click();
    for (let n=75;n<100;n++) await panel.getByLabel(`Fictional Applicant ${n}`,{exact:true}).check();
    await panel.getByText("Selected 100 / 100 fictional candidates.").waitFor();
    await panel.getByRole("button",{name:"Clear selected candidates"}).click();
    for (let n=0;n<3;n++) await panel.getByRole("button",{name:"Previous APPLY page"}).click();
    await panel.getByLabel("Fictional Applicant 0",{exact:true}).check();
    await panel.getByRole("button",{name:"Next APPLY page"}).click();
    await panel.getByRole("button",{name:"Previous APPLY page"}).click();
    assert.equal(await panel.getByLabel("Fictional Applicant 0",{exact:true}).isChecked(),true);
    await panel.getByRole("button",{name:"Load HUNT candidates"}).click();
    await panel.getByLabel("Fictional profile (unverified profile title)").check();
    await panel.getByLabel("I selected fictional fixtures and want to run this mock batch.").check();
    await panel.getByRole("button",{name:"Start fictional mock batch"}).click();
    await panel.getByText("Batch creation could not be confirmed.",{exact:false}).waitFor();
    await panel.getByRole("button",{name:"Retry same batch request"}).click();
    await panel.getByText("Fictional mock batch created.",{exact:false}).waitFor();
    await panel.getByText("State: pending.",{exact:false}).waitFor();
    await panel.getByRole("link",{name:/Open individual APPLY candidate section/}).waitFor();
    await panel.getByRole("button",{name:"Cancel unstarted work"}).click();
    await panel.getByText("State: cancelled.",{exact:false}).waitFor();
    await panel.getByText(/HUNT record .*: cancelled/).waitFor();
    await panel.getByRole("button",{name:"Load fictional batch history"}).click();
    await panel.getByRole("button",{name:`View batch ${created.id}`}).waitFor();
    // A disabled gate clears visible candidates and previous results across the workspace.
    unavailable=true; await panel.getByRole("button",{name:"Load fictional batch history"}).click();
    await panel.getByText("Candidate service is unavailable.",{exact:false}).waitFor();
    assert.equal(await panel.getByText(`Fictional mock batch ${created.id}`).count(),0);
    assert.equal(await panel.getByText("Fictional Applicant 0",{exact:true}).count(),0);
    unavailable=false;
    await panel.getByRole("button",{name:"Load APPLY candidates"}).click();
    await panel.getByRole("button",{name:"Load HUNT candidates"}).click();
    // Lose a second POST response and reload: a server-side fence safely resolves it.
    failNext=true;
    await panel.getByLabel("Fictional Applicant 0",{exact:true}).check();
    await panel.getByLabel("Fictional profile (unverified profile title)").check();
    await panel.getByLabel("I selected fictional fixtures and want to run this mock batch.").check();
    await panel.getByRole("button",{name:"Start fictional mock batch"}).click();
    await panel.getByText("Batch creation could not be confirmed.",{exact:false}).waitFor();
    await page.reload({waitUntil:"domcontentloaded",timeout:30000});
    await page.getByText("View requisition details").click();
    await panel.getByRole("button",{name:"Resolve unconfirmed batch"}).click();
    await panel.getByText("The earlier request was fenced",{exact:false}).waitFor();
    assert.equal(await panel.getByRole("button",{name:"Resolve unconfirmed batch"}).count(),0);
    await panel.getByRole("button",{name:"Load fictional batch history"}).click();
    await panel.getByRole("button",{name:`View batch ${created.id}`}).waitFor();
    deny=true; await panel.getByRole("button",{name:"Load fictional batch history"}).click();
    await panel.getByText("Candidate access is unavailable.",{exact:false}).waitFor();
    assert.equal(await panel.getByText(`Fictional mock batch ${created.id}`).count(),0);
    assert.equal(await panel.getByText("Fictional Applicant 0",{exact:true}).count(),0);
    console.log("PASS: fictional 10/25/50/100 selection, same-ID retry, progress, cancellation, history, reload reconciliation and access/unavailability clearing");
  } finally {await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
