// All records are fictional; every fetch/XHR is intercepted and external requests are blocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const uid = n => `10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const CLIENT=uid(1), OTHER_CLIENT=uid(2), JOB=uid(3), OWNER=uid(4), OTHER_OWNER=uid(5), APP=uid(6), HUNT=uid(7), AID=uid(8), IV=uid(9), Q=uid(10), ASSIGNMENT=uid(11), TEMPLATE=uid(12), R1=uid(13), R2=uid(14);
const TOKEN="fictional-recruiter-token", TOKEN2="fictional-recruiter-token-two";
const framework={competencies:[{name:"Fictional competency",description:"Fictional definition",weight:100}]};
const questionnaire={questions:[{competency_name:"Fictional competency",question:"Describe a fictional project.",evaluation_guidance:"Fictional guidance"}]};
const job=owner=>({id:JOB,client_id:CLIENT,owner_id:owner,title:"Fictional requisition",location:"Fictional location",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:owner,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:owner});
const interview=version=>({id:IV,candidate_kind:"apply",candidate_id:APP,status:"completed",revision:version,scheduled_at:"2026-12-29T10:00:00Z",duration_minutes:60,interviewer_name:"Fictional interviewer",notes:`Fictional interview note v${version}`,questions:[{id:Q,competency_name:"Fictional competency",question:"Describe a fictional project."}],answers:[{question_id:Q,answer:`Fictional interview answer v${version}`}],evaluations:[{competency_name:"Fictional competency",rating:70,evidence:`Fictional interview evidence v${version}`,note:"Fictional interviewer observation"}],framework_revision:1,framework,framework_approved_by:OWNER,framework_approved_at:"2026-12-23T10:00:00Z",created_by:OWNER,created_at:"2026-12-23T10:00:00Z",updated_by:OWNER,updated_at:"2026-12-23T10:00:00Z"});
const psych={assignment_id:ASSIGNMENT,candidate_kind:"apply",candidate_id:APP,template_id:TEMPLATE,template_version:1,template_kind:"leadership",layer:"foundation",source_version:"fictional-demo-v1",source_kind:"fictional_demo",response_version:1,link_revision:0,status:"completed",submitted_at:"2026-12-23T10:00:00Z",result:{schema_version:1,source:"Fictional demonstration",source_version:"fictional-demo-v1",layer:"foundation",validity:"Fictional demonstration only; not validated; not for hiring",leadership:{raw_score:30,core_index:66.67,comparison_index:6.67,band:"Solid",dimensions:Array.from({length:10},(_,i)=>({item_id:`fictional-${i}`,dimension:`Fictional dimension ${i}`,score:3}))},saboteur:null},validation_version:1};
function snapshot(version){const original=version===1?80:90, adjusted=version===1?75:45;return {client_id:CLIENT,job_id:JOB,version,release_id:version===1?R1:R2,released_by:OWNER,released_at:"2026-12-23T10:00:00Z",draft_revision:version,note:`Fictional shortlist note v${version}`,items:[{kind:"apply",id:APP,label:"Fictional applicant",note:"Fictional recruiter note",assessment:{assessment_id:AID,model_id:"fictional-mock-only",competency_revision:1,framework,assessment_result:{competencies:[{competency_name:"Fictional competency",score:original,rationale:`Fictional rationale v${version}`,evidence:[{source:"cv",question_id:null,quote:`Fictional CV evidence v${version}`}],missing_evidence:[]}]},overall_score:original,coverage:100,overrides:[{competency_name:"Fictional competency",score:adjusted,event_id:1,reason:"Fictional override reason",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z"}],adjusted_overall_score:adjusted,adjusted_coverage:100},interviews:[interview(version)],psychometric:[psych]},{kind:"hunt",id:HUNT,label:"Fictional unverified title",note:"",assessment:null}]};}
function gate(){let open,seen;const arrived=new Promise(r=>{seen=r;}),waiting=new Promise(r=>{open=r;});return {arrived,waiting,seen,open};}
async function main(){
 const base=new URL(process.env.TEST_URL||"http://127.0.0.1:13091");if(base.protocol!=="http:"||!["localhost","127.0.0.1"].includes(base.hostname)||base.username||base.password)throw new Error("Local frontend required.");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage();page.setDefaultTimeout(12000);const requests=[];
 let mode="ok", clientsGate=null, jobsGate=null, otherClientGate=null, liveCandidateEvidence="Fictional live evidence v1";
 const root=`/clients/${CLIENT}/jobs/${JOB}/shortlist`;
 page.on("request",req=>{if(["fetch","xhr"].includes(req.resourceType()))requests.push(`${req.method()} ${new URL(req.url()).pathname}`);});
 await page.route("**/*",route=>{const req=route.request();return new URL(req.url()).origin===base.origin&&!['fetch','xhr'].includes(req.resourceType())?route.continue():route.abort();});
 await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//,async route=>{
  const req=route.request(),u=new URL(req.url()),path=u.pathname;
  if(req.method()==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,PUT,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
  const token=(req.headers().authorization||"").replace(/^Bearer /,"");assert.ok([TOKEN,TOKEN2].includes(token));
  let status=200,data;
  if(path==="/clients"){
   if(token===TOKEN2&&clientsGate){clientsGate.seen();await clientsGate.waiting;}
   data=[{id:CLIENT,name:"Fictional client"},{id:OTHER_CLIENT,name:"Fictional other client"}];
  }else if(path===`/clients/${CLIENT}/jobs`){if(token===TOKEN2&&jobsGate){jobsGate.seen();await jobsGate.waiting;}data=[job(token===TOKEN?OWNER:OTHER_OWNER)];}
  else if(path===`/clients/${OTHER_CLIENT}/jobs`){if(otherClientGate){otherClientGate.seen();await otherClientGate.waiting;}data=[];}
  else if(path===root+"/releases")data={releases:[snapshot(2),snapshot(1)].map(({version,release_id,released_at,released_by,draft_revision})=>({version,release_id,released_at,released_by,draft_revision})),has_more:false};
  else if(path===root+"/releases/1"||path===root+"/releases/2"){
   if(typeof mode==="number"){status=mode;data={detail:"Unavailable"};}
   else data=snapshot(Number(path.at(-1)));
  } else if(path.endsWith("/application-link")){status=404;data={detail:"Unavailable"};}
  else if(path.includes("/applications/")){data={evidence:liveCandidateEvidence};}
  else {status=404;data={detail:"Not found"};}
  return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
 });
 async function workspace(){await page.goto(base.href,{waitUntil:"domcontentloaded",timeout:30000});await page.evaluate(token=>sessionStorage.setItem("session",token),TOKEN);await page.goto(new URL("/workspace",base).href,{waitUntil:"domcontentloaded",timeout:30000});await page.getByText("View requisition details").click();}
 async function openVersion(version){const panel=page.getByRole("region",{name:"Shortlist management"});await panel.getByRole("button",{name:"Load released versions"}).click();await panel.getByRole("button",{name:`View version ${version}`,exact:false}).click();return panel;}
 async function openPreview(panel){const section=panel.getByRole("region",{name:"Recruiter-only hiring manager preview"});await section.getByRole("button",{name:"Open recruiter-only preview"}).click();await section.getByLabel("Previewed released version").waitFor();return section;}
 try{
  await workspace();const panel=page.getByRole("region",{name:"Shortlist management"});
  let section=panel.getByRole("region",{name:"Recruiter-only hiring manager preview"});await section.getByText("Select a released shortlist version to preview.").waitFor();
  await openVersion(1);let before=requests.length;section=await openPreview(panel);await page.waitForTimeout(100);assert.equal(requests.length,before,"opening preview must not fetch or share data");
  await section.getByText("Recruiter-only prototype",{exact:false}).waitFor();await section.getByText("This preview does not grant manager access or send invitations",{exact:false}).waitFor();await section.getByText("external sharing is not configured",{exact:false}).waitFor();
  await section.getByText("Released shortlist version 1",{exact:false}).waitFor();await section.getByText("Fictional shortlist note v1",{exact:false}).waitFor();
  await section.getByText("Original AI score: 80 / 100",{exact:false}).waitFor();await section.getByText("Recruiter-adjusted score: 75 / 100",{exact:false}).waitFor();
  await section.getByText("Override reason: Fictional override reason",{exact:false}).waitFor();await section.getByText("Fictional CV evidence v1",{exact:false}).waitFor();
  await section.getByText("Fictional interview evidence v1",{exact:false}).waitFor();await section.getByText("not validated; not for hiring",{exact:false}).first().waitFor();
  await section.getByText("Fictional unverified title",{exact:false}).waitFor();await section.getByText("No captured assessment",{exact:false}).waitFor();await section.getByText("Interview records were not captured.").waitFor();await section.getByText("Psychometric results were not captured.").waitFor();
  assert.equal(await section.getByRole("link").count(),0);assert.equal(await section.getByRole("button").count(),1);
  liveCandidateEvidence="Fictional later live evidence";assert.equal(await section.getByText(liveCandidateEvidence,{exact:false}).count(),0);
  await panel.getByRole("button",{name:"View version 2",exact:false}).click();assert.equal(await section.getByLabel("Previewed released version").count(),0);section=await openPreview(panel);
  await section.getByText("Fictional interview evidence v2",{exact:false}).waitFor();assert.equal(await section.getByText("Fictional interview evidence v1",{exact:false}).count(),0);
  await panel.getByRole("button",{name:"View version 1",exact:false}).click();section=await openPreview(panel);await section.getByText("Fictional CV evidence v1",{exact:false}).waitFor();
  const stored=await page.evaluate(()=>JSON.stringify(Object.entries(sessionStorage)));for(const text of ["Fictional CV evidence","Fictional interview note","Fictional applicant"])assert.equal(stored.includes(text),false);
  otherClientGate=gate();await page.getByRole("button",{name:"Fictional other client"}).click();await otherClientGate.arrived;
  assert.equal(await page.getByLabel("Previewed released version").count(),0);assert.equal(await page.getByText("Fictional CV evidence v1",{exact:false}).count(),0);otherClientGate.open();await page.getByText("Your first draft will appear here.").waitFor();
  await page.getByRole("button",{name:"Fictional client",exact:true}).click();await page.getByText("View requisition details").click();await openVersion(1);await openPreview(panel);
  clientsGate=gate();jobsGate=gate();await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},TOKEN2);await clientsGate.arrived;
  await page.getByText("Loading clients…").waitFor();assert.equal(await page.getByLabel("Previewed released version").count(),0);clientsGate.open();await jobsGate.arrived;
  await page.getByText("Loading jobs…").waitFor();assert.equal(await page.getByText("Fictional CV evidence v1",{exact:false}).count(),0);jobsGate.open();await page.getByText("Fictional requisition").waitFor();
  for(const status of [401,403,404,503]){
   mode="ok";await workspace();const area=await openVersion(1);await openPreview(area);mode=status;
   await area.getByRole("button",{name:"View version 2",exact:false}).click();
   if(status===401)await page.waitForURL(/\/login(?:\?|$)/);else await area.getByText(status===503?"Shortlist service is unavailable":"Shortlist access is unavailable",{exact:false}).waitFor();
   assert.equal(await page.getByLabel("Previewed released version").count(),0);assert.equal(await page.getByText("Fictional CV evidence v1",{exact:false}).count(),0);
  }
  console.log("PASS: recruiter-only preview uses frozen versions, preserves missing data, makes no sharing calls, and clears on scope or access changes");
 }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
