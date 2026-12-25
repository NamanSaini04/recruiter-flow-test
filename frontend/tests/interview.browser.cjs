// Fictional data only. All API requests are intercepted; no live provider is contacted.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const id=n=>`10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const CLIENT=id(1),JOB=id(2),OWNER=id(3),APP=id(4),HUNT=id(5),RELEASE=id(6),AID=id(7);
const root=`/clients/${CLIENT}/jobs/${JOB}`, endpoint=root+"/interviews";
const framework={competencies:[{name:"Python",description:"Fictional coding competency",weight:50},{name:"Design",description:"Fictional design competency",weight:50}]};
const questionnaire={questions:[{competency_name:"Python",question:"Fictional screening question?",evaluation_guidance:"Review the example."},{competency_name:"Design",question:"Fictional design question?",evaluation_guidance:"Review the example."}]};
const app={id:APP,job_id:JOB,candidate_name:"Fictional Candidate",candidate_email:"fictional@example.test",status:"Applied",submitted_at:"2026-12-23T10:00:00Z",answers:[{question_id:1,answer:"Fictional screening response"},{question_id:2,answer:"Fictional design answer"}]};
const hunt={id:HUNT,job_id:JOB,source_url:"https://www.linkedin.com/in/fictional-person/",source_title:"Fictional profile",source_provider:"recruiter_submitted",status:"Hunted",linked_application_id:APP,link_revision:1,created_by:OWNER,created_at:"2026-12-23T10:00:00Z"};
const assessment={model_id:"fictional-mock-only",assessment_id:AID,application_id:APP,job_id:JOB,competency_revision:1,screening_revision:1,overall_score:null,coverage:50,assessment_result:{competencies:[{competency_name:"Python",score:80,rationale:"Fictional rationale",evidence:[{source:"screening",question_id:1,quote:"Fictional screening response"}],missing_evidence:[]},{competency_name:"Design",score:null,rationale:"Missing design evidence",evidence:[],missing_evidence:["Further example"]}]}};
const release={client_id:CLIENT,job_id:JOB,version:1,release_id:RELEASE,released_by:OWNER,released_at:"2026-12-24T12:00:00Z",draft_revision:1,note:"Fictional release",items:[{kind:"apply",id:APP,label:app.candidate_name,note:"",assessment:null}]};

async function main(){
 const url=new URL(process.env.TEST_URL||"http://127.0.0.1:13091");
 if(url.protocol!=="http:"||!["localhost","127.0.0.1"].includes(url.hostname)||url.username||url.password)throw Error("Local frontend required");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage();page.setDefaultTimeout(10000);
 let interview=null, original=null, latestUpdate=null, createAttempt=null, updateAttempt=null, uncertainAttempt=null, createState=0, updateState=0, mode="ok", scoreMode="ok", unexpected=[];
 let markInterview, releaseInterview, markBusy, releaseBusy, markRead, releaseRead;
 const interviewHeld=new Promise(resolve=>{markInterview=resolve;}), busyHeld=new Promise(resolve=>{markBusy=resolve;}), readHeld=new Promise(resolve=>{markRead=resolve;});
 await page.route("**/*",route=>{const req=route.request();return new URL(req.url()).origin===url.origin && !["fetch","xhr"].includes(req.resourceType())?route.continue():route.abort();});
 await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//,async route=>{
  const req=route.request(),parsed=new URL(req.url()),path=parsed.pathname,method=req.method();
  if(method==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,PUT,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
  assert.equal(req.headers().authorization,"Bearer fictional-recruiter-token");
  let data={},status=200;
  if(path==="/clients"&&method==="POST"){markBusy();await new Promise(resolve=>{releaseBusy=resolve;});status=503;data={detail:"Fictional failure"};}
  else if(path==="/clients")data=[{id:CLIENT,name:"Fictional Company"}];
  else if(path==="/recruiter/setup"&&method==="GET")data={setup:null};
  else if(path===`/clients/${CLIENT}/jobs`)data=[{id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Fictional Engineer",location:"Dubai",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER}];
  else if(path.endsWith("/application-link")){status=404;}
  else if(path===root+"/applications")data={applications:[app],has_more:false};
  else if(path===root+"/hunt/candidates")data={candidates:[hunt],has_more:false};
  else if(path===root+`/applications/${APP}/review`)data={application_id:APP,job_id:JOB,stage:"Applied",assessment_id:AID,adjusted_overall_score:null,adjusted_coverage:50,overrides:[],events:[],has_more:false};
  else if(path===root+`/applications/${APP}/assessment`)data={assessment};
  else if(path===root+`/applications/${APP}/assessment-context`)data={application_id:APP,job_id:JOB,competency_revision:1,screening_revision:1,competency_framework:framework};
  else if(path===root+`/hunt/candidates/${HUNT}/assessment`)data={assessment:null,overrides:[],events:[],has_more:false,is_latest:false,adjusted_overall_score:null,adjusted_coverage:null};
  else if(path===root+"/shortlist/draft")data={revision:0,note:"",items:[]};
  else if(path===root+"/shortlist/capabilities")data={review_mode:"enhanced"};
  else if(path===root+"/shortlist/releases")data={releases:[{version:1,release_id:RELEASE,released_at:release.released_at,released_by:OWNER,draft_revision:1}],has_more:false};
  else if(path===root+"/shortlist/releases/1")data=release;
  else if(interview && path===`/module9/interviewer${root}/interviews/${interview.id}/scorecards`){
   assert.equal(parsed.searchParams.get("candidate_kind"),"apply");
   if(scoreMode==="disabled"){status=503;data={detail:"Unavailable"};}
   else { const items=[id(20),id(21)].map((person,index)=>({assignment_id:id(30+index),interview_id:interview.id,client_id:scoreMode==="forged"?id(99):CLIENT,job_id:JOB,candidate_kind:"apply",interviewer_id:person,revision:1,request_id:id(40+index),actor_id:person,created_at:"2026-12-24T11:00:00Z",evaluations:[{competency_name:"Python",rating:index+3,evidence:`Fictional interviewer evidence ${index+1}`,note:""}]})); data={items,has_more:false}; }
  }
  else if(path===endpoint && method==="GET"){
   if(mode==="disabled"){status=503;data={detail:"Unavailable"};}
   else if(mode==="error"){status=500;data={detail:"Fictional failure"};}
   else if(mode==="denied"){status=403;data={detail:"Denied"};}
   else if(mode==="hold-list"){markRead();await new Promise(resolve=>{releaseRead=resolve;});data={interviews:[interview],has_more:false};}
   else {const kind=parsed.searchParams.get("candidate_kind"),cid=parsed.searchParams.get("candidate_id");assert.ok(["apply","hunt"].includes(kind));data={interviews:kind==="apply"&&cid===APP&&interview?[interview]:[],has_more:false};}
  }
  else if(path===endpoint && method==="POST"){
   const body=req.postDataJSON();assert.equal(body.candidate_kind,"apply");assert.equal(body.candidate_id,APP);assert.equal(body.expected_framework_revision,1);assert.equal(body.questions.length,3);assert.equal(body.questions.filter(q=>q.competency_name==="Python").length,2);
   if(mode==="stale-create"){status=409;data={detail:"Framework changed"};}
   else if(createState===0){createState=1;status=422;data={detail:"Invalid fictional data"};}
   else if(createState===1){createState=2;createAttempt=body;interview={id:body.interview_id,candidate_kind:body.candidate_kind,candidate_id:body.candidate_id,status:"scheduled",revision:1,scheduled_at:body.scheduled_at,duration_minutes:body.duration_minutes,interviewer_name:body.interviewer_name,notes:"",questions:body.questions,answers:[],evaluations:[],framework_revision:1,framework,framework_approved_by:OWNER,framework_approved_at:"2026-12-23T10:00:00Z",created_by:OWNER,created_at:"2026-12-24T10:00:00Z",updated_by:OWNER,updated_at:"2026-12-24T10:00:00Z"};original=structuredClone(interview);return route.abort("failed");}
   else {assert.deepEqual(body,createAttempt);data=interview;}
  }
  else if(interview && path===endpoint+`/${interview.id}/update` && method==="POST"){
   const body=req.postDataJSON();
   if(mode==="stale-update"){assert.equal(body.expected_revision,2);interview={...interview,revision:3,notes:"Fictional concurrent update",updated_at:"2026-12-24T12:00:00Z"};mode="ok";status=409;data={detail:"Interview changed"};}
   else if(mode==="uncertain-update"){assert.equal(body.expected_revision,3);uncertainAttempt=body;mode="uncertain-conflict";markInterview();await new Promise(resolve=>{releaseInterview=resolve;});status=409;data={detail:"Interview changed"};}
   else if(mode==="uncertain-conflict"){assert.deepEqual(body,uncertainAttempt);status=409;data={detail:"Interview changed"};}
   else {assert.equal(body.expected_revision,1);assert.equal(body.status,"completed");assert.equal(body.notes,"Fictional recruiter notes");assert.equal(body.answers[0].answer,"Fictional spoken answer");assert.equal(body.evaluations[0].rating,72);assert.equal(body.evaluations[0].evidence,"Fictional example observed");assert.equal(body.evaluations.length,1);
    if(updateState===0){updateState=1;updateAttempt=body;interview={...interview,status:body.status,revision:2,scheduled_at:body.scheduled_at,duration_minutes:body.duration_minutes,interviewer_name:body.interviewer_name,notes:body.notes,answers:body.answers,evaluations:body.evaluations,updated_at:"2026-12-24T11:00:00Z"};latestUpdate=structuredClone(interview);return route.abort("failed");}
    assert.deepEqual(body,updateAttempt);data=latestUpdate;}
  }
  else if(interview && path===endpoint+`/${interview.id}` && method==="GET")data=interview;
  else if(interview && path===endpoint+`/${interview.id}/history`)data={interview,versions:[{revision:2,action:"updated",actor_id:OWNER,created_at:"2026-12-24T11:00:00Z",record:latestUpdate},{revision:1,action:"created",actor_id:OWNER,created_at:"2026-12-24T10:00:00Z",record:original}],has_more:false};
  else {unexpected.push(`${method} ${path}`);status=404;}
  return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
 });
 try {
  await page.goto(url.href,{waitUntil:"domcontentloaded",timeout:30000});await page.evaluate(()=>sessionStorage.setItem("session","fictional-recruiter-token"));await page.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});await page.getByText("View requisition details").click();
  const panel=page.getByRole("region",{name:"Interview management"});
  await panel.getByText("no calendar event or invitation",{exact:false}).waitFor();await panel.getByText("Do not infer personality",{exact:false}).first().waitFor();
  await panel.getByRole("button",{name:"Load APPLY interview candidates"}).click();await panel.getByLabel("Interview candidate").selectOption(APP);
  await panel.getByLabel("Scheduled local time").fill("2026-12-29T10:30");await panel.getByLabel("Duration in minutes").fill("45");await panel.getByLabel("Interviewer name (recorded by recruiter)").fill("Fictional Interviewer");await panel.getByLabel("Question 1 for Python").fill("What did you build?");await panel.getByRole("button",{name:"Add question for Python"}).click();await panel.getByLabel("Question 2 for Python").fill("How did you test it?");await panel.getByLabel("Question 1 for Design").fill("Describe the design.");
  await panel.getByRole("button",{name:"Save interview schedule"}).click();await panel.getByText("The interview was not saved.",{exact:false}).waitFor();assert.equal(await panel.getByRole("button",{name:"Save interview schedule"}).isDisabled(),false);
  await panel.getByLabel("Question 1 for Python").fill("Describe a fictional project.");await panel.getByRole("button",{name:"Save interview schedule"}).click();await panel.getByText("is unconfirmed.",{exact:false}).waitFor();assert.equal(await panel.getByLabel("Question 1 for Python").isDisabled(),true);
  await panel.getByRole("button",{name:"Retry same interview request"}).click();await panel.getByText("Interview saved.",{exact:false}).waitFor();
  await panel.getByLabel("Interview status").selectOption("completed");await panel.getByLabel("Recorded answer 1 for Python").fill("Fictional spoken answer");await panel.getByLabel("Recorded answer 2 for Python").fill("Fictional testing answer");await panel.getByLabel("Interview notes").fill("Fictional recruiter notes");await panel.getByLabel("Human rating for Python (optional)").fill("72");await panel.getByLabel("Recorded evidence for Python").fill("Fictional example observed");await panel.getByRole("button",{name:"Save interview version"}).click();await panel.getByText("is unconfirmed.",{exact:false}).waitFor();
  await panel.getByRole("button",{name:"Retry same interview request"}).click();await panel.getByText("Interview version saved.",{exact:false}).waitFor();await panel.getByText("version 2",{exact:false}).first().waitFor();
  const report=panel.getByRole("region",{name:"Interview records"});await report.getByRole("button",{name:"Load interview records"}).click();await report.getByText("72 / 100 (human-entered)",{exact:false}).waitFor();await report.getByText("No evaluation recorded",{exact:false}).waitFor();await report.getByRole("button",{name:"View interview version history"}).click();await report.getByText("Version 2: updated",{exact:false}).waitFor();
  await panel.getByRole("button",{name:"Load HUNT interview candidates"}).click();await panel.getByLabel("Interview candidate").selectOption(HUNT);const huntReport=panel.getByRole("region",{name:"Interview records"});await huntReport.getByRole("button",{name:"Load interview records"}).click();await huntReport.getByText("No interviews recorded.").waitFor();
  await page.getByRole("button",{name:"Load applicants"}).click();const card=page.getByRole("group",{name:"Fictional Candidate"});const cardReport=card.getByRole("region",{name:"Interview records"});await cardReport.getByRole("button",{name:"Load interview records"}).click();await cardReport.getByText("72 / 100 (human-entered)",{exact:false}).waitFor();await cardReport.getByText("No evaluation recorded",{exact:false}).waitFor();
  const compare=page.getByRole("region",{name:"Candidate comparison"});await compare.getByRole("button",{name:"Load APPLY applications"}).click();await compare.getByLabel("Fictional Candidate").check();await compare.getByRole("button",{name:"Load saved HUNT profiles"}).click();await compare.getByLabel("Fictional profile (unverified profile title)").check();await compare.getByRole("button",{name:"Compare selected candidates"}).click();
  const table=compare.getByRole("table",{name:"Candidate assessment comparison"}), reports=table.getByRole("region",{name:"Interview records"});await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).waitFor();await reports.nth(0).getByText("No evaluation recorded",{exact:false}).waitFor();await reports.nth(0).getByText("Recorded interview data: 1 of 2 competencies rated; 2 of 3 structured questions answered.",{exact:false}).waitFor();await reports.nth(0).getByText("Fictional example observed",{exact:false}).waitFor();await reports.nth(0).getByText("version 2",{exact:false}).first().waitFor();await reports.nth(1).getByRole("button",{name:"Load interview records"}).click();await reports.nth(1).getByText("No interviews recorded.").waitFor();assert.equal(await table.getByText("Original AI score: 80 / 100.").count(),1);
  if(process.env.TEST_SEPARATE_INTERVIEWER === "true") {
  const separate=reports.nth(0).getByRole("region",{name:"Separate interviewer scorecards"});
  await separate.getByRole("button",{name:"Load separate interviewer scorecards"}).click();
  await separate.getByText("Fictional interviewer evidence 1").waitFor();
  await separate.getByText("Fictional interviewer evidence 2").waitFor();
  assert.equal(await separate.getByText("Not rated",{exact:false}).count(),2);
  assert.equal(await separate.getByText("3 / 5 (interviewer)",{exact:false}).count(),1);
  assert.equal(await separate.getByText("4 / 5 (interviewer)",{exact:false}).count(),1);
  assert.equal(await table.getByText("Original AI score: 80 / 100.").count(),1);
  scoreMode="forged";await separate.getByRole("button",{name:"Load separate interviewer scorecards"}).click();
  await separate.getByText("Separate interviewer scorecards could not be loaded.",{exact:false}).waitFor();
  assert.equal(await separate.getByText("Fictional interviewer evidence 1").count(),0);
  scoreMode="disabled";await separate.getByRole("button",{name:"Load separate interviewer scorecards"}).click();
  await separate.getByText("Separate interviewer scorecards are disabled or unavailable.").waitFor();scoreMode="ok";
  }
  mode="error";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await reports.nth(0).getByText("Interview records could not be loaded.",{exact:false}).waitFor();assert.equal(await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).count(),0);mode="ok";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).waitFor();
  mode="disabled";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await reports.nth(0).getByText("Interview management is disabled or unavailable.").waitFor();assert.equal(await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).count(),0);assert.equal(await table.count(),1);mode="ok";
  await card.getByRole("button",{name:"Select for shortlist draft"}).click();const shortlist=page.getByRole("region",{name:"Shortlist management"});await shortlist.getByRole("button",{name:"Load shortlist draft"}).click();await shortlist.getByRole("button",{name:"Add queued candidates to draft"}).click();const draft=shortlist.getByRole("group",{name:"APPLY: Fictional Candidate"});await draft.getByLabel("Recruiter note").waitFor();await shortlist.getByRole("button",{name:"Review evidence for release"}).waitFor();
  await shortlist.getByRole("button",{name:"Load released versions"}).click();await shortlist.getByRole("button",{name:/View version 1/}).click();const snapshot=shortlist.getByLabel("Released shortlist snapshot");await snapshot.getByText("Fictional release",{exact:false}).waitFor();assert.equal(await snapshot.getByText("72 / 100 (human-entered)",{exact:false}).count(),0);assert.equal(await snapshot.getByText("Fictional interviewer evidence 1",{exact:false}).count(),0);
  await panel.getByRole("button",{name:"Load APPLY interview candidates"}).click();await panel.getByLabel("Interview candidate").selectOption(APP);await panel.getByRole("button",{name:"Load candidate interviews"}).click();await panel.getByRole("button",{name:"Open interview"}).click();
  await panel.getByLabel("Interview notes").fill("Fictional stale edit");mode="stale-update";await panel.getByRole("button",{name:"Save interview version"}).click();
  await panel.getByText("The interview was not saved because it changed.",{exact:false}).waitFor();assert.equal(await panel.getByRole("button",{name:"Retry same interview request"}).count(),0);assert.equal(await panel.getByRole("button",{name:"Save interview version"}).count(),0);
  await panel.getByRole("button",{name:"Load candidate interviews"}).click();await panel.getByRole("button",{name:"Open interview"}).click();assert.equal(await panel.getByLabel("Interview notes").inputValue(),"Fictional concurrent update");
  mode="ok";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).waitFor();
  mode="hold-list";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await readHeld;
  await panel.getByLabel("Interview notes").fill("Fictional uncertain edit");mode="uncertain-update";await panel.getByRole("button",{name:"Save interview version"}).click();await interviewHeld;
  await page.getByLabel("New client name").fill("Fictional other client");await page.getByRole("button",{name:"Add client"}).click();await busyHeld;await panel.getByText("Interview controls are temporarily unavailable.").waitFor();
  assert.equal(await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).count(),0);
  releaseRead();releaseInterview();releaseBusy();await panel.getByText("is unconfirmed.",{exact:false}).waitFor();await panel.getByRole("button",{name:"Retry same interview request"}).click();await panel.getByText("The request remains frozen",{exact:false}).waitFor();assert.equal(await reports.nth(0).getByText("72 / 100 (human-entered)",{exact:false}).count(),0);
  mode="ok";await compare.getByRole("button",{name:"Load APPLY applications"}).click();await compare.getByLabel("Fictional Candidate").check();await compare.getByRole("button",{name:"Load saved HUNT profiles"}).click();await compare.getByLabel("Fictional profile (unverified profile title)").check();await compare.getByRole("button",{name:"Compare selected candidates"}).click();
  mode="denied";await reports.nth(0).getByRole("button",{name:"Load interview records"}).click();await compare.getByText("Candidate access is unavailable.",{exact:false}).waitFor();assert.equal(await compare.getByRole("table").count(),0);
  mode="stale-create";await page.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});await page.getByText("View requisition details").click();
  const freshPanel=page.getByRole("region",{name:"Interview management"});await freshPanel.getByRole("button",{name:"Load APPLY interview candidates"}).click();await freshPanel.getByLabel("Interview candidate").selectOption(APP);
  await freshPanel.getByLabel("Scheduled local time").fill("2026-12-29T10:30");await freshPanel.getByLabel("Duration in minutes").fill("45");await freshPanel.getByLabel("Interviewer name (recorded by recruiter)").fill("Fictional Interviewer");await freshPanel.getByLabel("Question 1 for Python").fill("Describe a fictional project.");await freshPanel.getByRole("button",{name:"Add question for Python"}).click();await freshPanel.getByLabel("Question 2 for Python").fill("How was it tested?");await freshPanel.getByLabel("Question 1 for Design").fill("Describe the design.");
  await freshPanel.getByRole("button",{name:"Save interview schedule"}).click();await freshPanel.getByText("The interview was not saved because the requisition or framework changed.",{exact:false}).waitFor();assert.equal(await freshPanel.getByRole("button",{name:"Retry same interview request"}).count(),0);assert.equal(await freshPanel.getByRole("button",{name:"Save interview schedule"}).isDisabled(),true);
  assert.deepEqual(unexpected,[]);
  console.log("PASS: fictional scheduling, confirmed-conflict recovery, uncertain same-ID retry, human evidence, versions, HUNT isolation, comparison and access clearing");
 } finally {await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
