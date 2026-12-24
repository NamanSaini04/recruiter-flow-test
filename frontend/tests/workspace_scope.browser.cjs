// Fictional local UI test. All fetch/XHR requests are intercepted and no external network is allowed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const uid = n => `10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const CLIENT=uid(1), CLIENT2=uid(2), JOB=uid(3), NEXT_JOB=uid(4), OTHER_JOB=uid(5), OWNER=uid(6), OTHER_OWNER=uid(7), APP=uid(8), RELEASE=uid(9), CREATED_CLIENT=uid(11), STALE_CLIENT=uid(12);
const A="fictional-recruiter-token-a", B="fictional-recruiter-token-b", C="fictional-recruiter-token-c";
const framework={competencies:[{name:"Fictional competency",description:"Fictional description",weight:100}]};
const questionnaire={questions:[{competency_name:"Fictional competency",question:"Describe a fictional task.",evaluation_guidance:"Fictional guidance"}]};
const job=(id,clientId,owner,title)=>({id,client_id:clientId,owner_id:owner,title,location:"Fictional location",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:owner,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:owner});
const draft={revision:1,note:"Private fictional draft",items:[{kind:"apply",id:APP,label:"Fictional saved candidate",note:"Fictional candidate note"}]};
const release={client_id:CLIENT,job_id:JOB,version:1,release_id:RELEASE,released_by:OWNER,released_at:"2026-12-23T10:00:00Z",draft_revision:1,note:"Private fictional snapshot",items:[{...draft.items[0],assessment:null}]};
const event={id:1,action:"draft_saved",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z",revision:1,version:null,details:{added:[{kind:"apply",id:APP}],removed:[],item_notes_changed:[],shortlist_note_changed:true}};
function gate(){let open,seen;const arrived=new Promise(r=>{seen=r;}), waiting=new Promise(r=>{open=r;});return {arrived, waiting, open, seen};}
async function main(){
 const target=new URL(process.env.TEST_URL||"http://127.0.0.1:13081");
 if(target.protocol!=="http:"||!["localhost","127.0.0.1"].includes(target.hostname)||target.username||target.password)throw new Error("Local frontend required.");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage();page.setDefaultTimeout(12000);
 let busyGate=null,createGate=null,clientsGate=null,jobsGate=null,staleClientGate=null,denyHunt=false;
 const root=`/clients/${CLIENT}/jobs/${JOB}`;
 await page.route("**/*",route=>{const req=route.request();return new URL(req.url()).origin===target.origin&&!['fetch','xhr'].includes(req.resourceType())?route.continue():route.abort();});
 await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//,async route=>{
  const req=route.request(), url=new URL(req.url()), path=url.pathname, method=req.method();
  if(method==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,PUT,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
  const token=(req.headers().authorization||"").replace(/^Bearer /,"");assert.ok([A,B,C].includes(token));
  let status=200,data;
  if(path==="/clients"&&method==="POST"){
   const name=req.postDataJSON().name;
   if(name==="Fictional pending client"){assert.equal(token,A);assert.ok(busyGate);busyGate.seen();await busyGate.waiting;status=422;data={detail:"Fictional request declined"};}
   else if(name==="Fictional created client"){assert.equal(token,A);status=201;data={id:CREATED_CLIENT,name};}
   else if(name==="Fictional stale client"){assert.equal(token,C);assert.ok(staleClientGate);staleClientGate.seen();await staleClientGate.waiting;status=201;data={id:STALE_CLIENT,name};}
   else throw new Error("Unexpected fictional client request");
  } else if(path==="/clients"&&method==="GET"){
   if(clientsGate&&[B,C].includes(token)){clientsGate.seen();await clientsGate.waiting;}
   data=token===C?[{id:CLIENT2,name:"Fictional Studio Two"}]:[{id:CLIENT,name:"Fictional Studio"},{id:CLIENT2,name:"Fictional Studio Two"}];
  } else if(path===`/clients/${CREATED_CLIENT}/jobs`&&method==="GET")data=[];
  else if(path===`/clients/${CLIENT}/jobs`&&method==="POST"){
   assert.ok(createGate);createGate.seen();await createGate.waiting;
   if(token===B){status=401;data={detail:"Old session expired"};}
   else {status=201;data=job(uid(10),CLIENT,OWNER,"Late old-scope job");}
  } else if((path===`/clients/${CLIENT}/jobs`||path===`/clients/${CLIENT2}/jobs`)&&method==="GET"){
   if(jobsGate&&([B,C].includes(token)||(token===A&&path===`/clients/${CLIENT2}/jobs`))){jobsGate.seen();await jobsGate.waiting;}
   data=token===A?[job(JOB,CLIENT,OWNER,"Fictional original job")]:token===B?[job(NEXT_JOB,CLIENT,OTHER_OWNER,"Fictional refreshed job")]:[job(OTHER_JOB,CLIENT2,OTHER_OWNER,"Fictional second-client job")];
  } else if(path===root+"/shortlist/draft")data=draft;
  else if(path===root+"/shortlist/capabilities")data={review_mode:"legacy"};
  else if(path===root+"/shortlist/releases"&&method==="GET")data={releases:[{version:1,release_id:RELEASE,released_by:OWNER,released_at:release.released_at,draft_revision:1}],has_more:false};
  else if(path===root+"/shortlist/releases/1")data=release;
  else if(path===root+"/shortlist/history")data={events:[event],has_more:false};
  else if(path===root+"/hunt/candidates"&&denyHunt){status=403;data={detail:"Denied"};}
  else if(path.endsWith("/application-link")){status=404;data={};}
  else {status=404;data={detail:"Not found"};}
  return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
 });
 try{
  await page.goto(target.href,{waitUntil:"domcontentloaded",timeout:30000});
  await page.evaluate(token=>sessionStorage.setItem("session",token),A);
  await page.goto(new URL("/workspace",target).href,{waitUntil:"domcontentloaded",timeout:30000});
  await page.getByText("View requisition details").click();
  const panel=page.getByRole("region",{name:"Shortlist management"});
  await panel.getByRole("button",{name:"Load shortlist draft"}).click();
  await panel.getByRole("button",{name:"Load released versions"}).click();
  await panel.getByRole("button",{name:"View version 1",exact:false}).click();
  await panel.getByRole("button",{name:"Load shortlist audit history"}).click();
  await panel.getByText("Private fictional snapshot",{exact:false}).waitFor();
  await panel.getByText("Draft saved",{exact:false}).waitFor();
  await panel.getByLabel("Shortlist notes").fill("Unsaved fictional note");
  busyGate=gate();
  await page.getByLabel("New client name").fill("Fictional pending client");
  await page.getByRole("button",{name:"Add client"}).click();await busyGate.arrived;
  await panel.getByText("Loading shortlist…").waitFor();
  assert.equal(await panel.getByLabel("Shortlist notes").count(),0);
  assert.equal(await panel.getByLabel("Released shortlist snapshot").count(),0);
  assert.equal(await panel.getByText("Draft saved",{exact:false}).count(),0);
  assert.equal(await panel.getByText("Fictional saved candidate",{exact:false}).count(),0);
  busyGate.open();await panel.getByLabel("Shortlist notes").waitFor();
  assert.equal(await panel.getByLabel("Shortlist notes").inputValue(),"Unsaved fictional note");
  await panel.getByText("Private fictional snapshot",{exact:false}).waitFor();
  await panel.getByText("Draft saved",{exact:false}).waitFor();
  // A sibling access denial invalidates the epoch and clears even unsaved data.
  denyHunt=true;
  await page.getByRole("region",{name:"HUNT candidates"}).getByRole("button",{name:"Load saved HUNT candidates"}).click();
  await panel.getByText("Shortlist access is unavailable",{exact:false}).waitFor();
  assert.equal(await panel.getByLabel("Shortlist notes").count(),0);
  assert.equal(await panel.getByLabel("Released shortlist snapshot").count(),0);
  assert.equal(await panel.getByText("Draft saved",{exact:false}).count(),0);
  // Successful creation intentionally selects the new client. Its notice
  // belongs to that new scope, while later client changes clear it.
  await page.getByLabel("New client name").fill("Fictional created client");
  await page.getByRole("button",{name:"Add client"}).click();
  await page.getByText("Client added. Enter a role title and location to save the first draft.",{exact:false}).waitFor();
  assert.equal(await page.getByRole("button",{name:"Fictional created client"}).getAttribute("aria-pressed"),"true");
  await page.getByRole("button",{name:"Fictional Studio",exact:true}).click();
  await page.getByText("Fictional original job").waitFor();await page.getByText("View requisition details").click();
  assert.equal(await page.getByText("Client added. Enter a role title",{exact:false}).count(),0);
  // Selecting another client hides the old job immediately. Even if a bad
  // server response contains the prior client's row, it must not render.
  jobsGate=gate();await page.getByRole("button",{name:"Fictional Studio Two"}).click();await jobsGate.arrived;
  await page.getByText("Loading jobs…").waitFor();assert.equal(await page.getByText("Fictional original job").count(),0);
  jobsGate.open();await page.getByText("Unexpected requisition response.").waitFor();
  assert.equal(await page.getByText("Fictional original job").count(),0);assert.equal(await page.getByLabel("Released shortlist snapshot").count(),0);
  jobsGate=null;await page.getByRole("button",{name:"Fictional Studio",exact:true}).click();
  await page.getByText("Fictional original job").waitFor();await page.getByText("View requisition details").click();
  // A create request begun under A must not append to B's same-client list.
  createGate=gate();await page.locator("#job-form").getByLabel("Role title").fill("Late old-scope job");await page.locator("#job-form").getByLabel("Location",{exact:true}).fill("Fictional location");
  await page.getByRole("button",{name:"Save draft",exact:true}).click();await createGate.arrived;
  clientsGate=gate();jobsGate=gate();
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},B);await clientsGate.arrived;
  await page.getByText("Loading clients…").waitFor();assert.equal(await page.getByText("Fictional original job").count(),0);assert.equal(await page.getByLabel("Released shortlist snapshot").count(),0);
  clientsGate.open();await jobsGate.arrived;await page.getByText("Loading jobs…").waitFor();
  assert.equal(await page.getByText("Fictional original job").count(),0);assert.equal(await page.getByText("Private fictional snapshot",{exact:false}).count(),0);
  jobsGate.open();await page.getByText("Fictional refreshed job").waitFor();
  createGate.open();await page.waitForTimeout(300);assert.equal(await page.getByText("Late old-scope job",{exact:true}).count(),0);
  // A delayed 401 from B after switching to C must not sign out C or reveal B.
  createGate=gate();await page.locator("#job-form").getByLabel("Role title").fill("Fictional pending B job");await page.locator("#job-form").getByLabel("Location",{exact:true}).fill("Fictional location");
  await page.getByRole("button",{name:"Save draft",exact:true}).click();await createGate.arrived;
  clientsGate=gate();jobsGate=gate();
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},C);await clientsGate.arrived;
  await page.getByText("Loading clients…").waitFor();assert.equal(await page.getByText("Fictional refreshed job").count(),0);
  clientsGate.open();await jobsGate.arrived;await page.getByText("Loading jobs…").waitFor();assert.equal(await page.getByText("Fictional refreshed job").count(),0);
  jobsGate.open();await page.getByText("Fictional second-client job").waitFor();createGate.open();await page.waitForTimeout(300);
  assert.ok(new URL(page.url()).pathname.endsWith("/workspace"));assert.equal(await page.evaluate(()=>sessionStorage.getItem("session")),C);
  assert.equal(await page.getByText("Fictional pending B job",{exact:true}).count(),0);
  // An old-session successful create response must not add a client or show
  // its success notice after the token has changed.
  staleClientGate=gate();await page.getByLabel("New client name").fill("Fictional stale client");
  await page.getByRole("button",{name:"Add client"}).click();await staleClientGate.arrived;
  clientsGate=gate();jobsGate=gate();
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},B);await clientsGate.arrived;
  clientsGate.open();await jobsGate.arrived;jobsGate.open();await page.getByText("Fictional refreshed job").waitFor();
  staleClientGate.open();await page.waitForTimeout(300);
  assert.equal(await page.getByRole("button",{name:"Fictional stale client"}).count(),0);
  assert.equal(await page.getByText("Client added. Enter a role title",{exact:false}).count(),0);
  assert.equal(await page.evaluate(()=>sessionStorage.getItem("session")),B);
  console.log("PASS: disabled shortlist hides sensitive state, restores same-scope edits, clears on denial, and fences delayed token/client reads and mutations");
 }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
