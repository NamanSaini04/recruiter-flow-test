// Offline browser workflow: all APIs intercepted and all candidates fictional.
const assert = require("node:assert/strict");
const {chromium} = require("playwright");
const {items,responses,demoIntegrated:result} = require("./psychometricFixture.cjs");
const id=n=>`10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const CLIENT=id(1),JOB=id(2),OWNER=id(3),APP=id(4),TEMPLATE=id(5),ASSIGNMENT=id(6);
const CAP="fixture-capability-ABCDEFGHIJKLMNOPQRSTUVWXYZabcd";
const framework={competencies:[{name:"Python",description:"Programming",weight:100}]};
const questionnaire={questions:[{competency_name:"Python",question:"Describe a project.",evaluation_guidance:"Review."}]};
const applicant={id:APP,job_id:JOB,candidate_name:"Fictional Candidate",candidate_email:"fictional@example.test",status:"Applied",answers:[{question_id:1,answer:"Fictional."}]};
const template={id:TEMPLATE,version:1,kind:"integrated",label:"Fictional assessment",layer:"foundation",source_kind:"fictional_demo",source_version:"fictional-demo-v1"};
const presentation={assignment_id:ASSIGNMENT,status:"pending",response_version:0,source_kind:"fictional_demo",items};
async function main(){
 const url=new URL(process.env.TEST_URL||"http://127.0.0.1:13071"); if(url.protocol!=="http:"||!["localhost","127.0.0.1"].includes(url.hostname)||url.username||url.password)throw Error("Local frontend required");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage();page.setDefaultTimeout(10000);
 let assignment=null,submitAttempt=null,deny=false,unavailable=false,failAssignment=false,lostAssignmentId=null;
 let holdHistory=false,holdTemplates=false,releaseHistory,releaseTemplates,historyStarted,templatesStarted;
 await page.route("**/*", route=>{const req=route.request();return new URL(req.url()).origin===url.origin&&!["fetch","xhr"].includes(req.resourceType())?route.continue():route.abort();});
 await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//,async route=>{
  const req=route.request(), path=new URL(req.url()).pathname,root=`/clients/${CLIENT}/jobs/${JOB}`,p=root+"/psychometric";
  if(req.method()==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
  const publicPath=path.startsWith("/psychometric/candidate/");assert.equal(req.headers().authorization,`Bearer ${publicPath?CAP:"fictional-recruiter-token"}`);assert.ok(!req.url().includes(CAP));
  let data={},status=200;
  if(path==="/clients")data=[{id:CLIENT,name:"Fictional Studio"}];
  else if(path===`/clients/${CLIENT}/jobs`)data=[{id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Fictional Engineer",location:"Dubai",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER}];
  else if(path.endsWith("/application-link")){status=404;}
  else if(path===root+"/applications")data={applications:[applicant],has_more:false};
  else if(path===p+"/templates"){if(holdTemplates){templatesStarted();await new Promise(resolve=>{releaseTemplates=resolve;});}data={templates:[template]};}
  else if(path===p+"/assignments" && req.method()==="POST"){
   const b=req.postDataJSON();assert.equal(b.candidate_id,APP);assert.equal(b.template_id,TEMPLATE);if(failAssignment){lostAssignmentId=b.assignment_id;return route.abort("failed");}assignment={id:b.assignment_id,status:"pending",candidate_kind:"apply",candidate_id:APP,template_id:TEMPLATE,template_version:1,template_kind:"integrated",layer:"foundation",response_version:0,link_revision:0,source_kind:"fictional_demo",source_version:"fictional-demo-v1"};data={assignment,capability:CAP};
  }
  else if(path===p+"/assignments" && req.method()==="GET"){
   if(deny){status=403;}else if(unavailable){status=503;}else data={assignments:assignment?[{...assignment,latest_result:assignment.status==="completed"?result:null}]:[]};
  }
  else if(path===p+`/assignments/${assignment?.id}/history`){if(holdHistory){historyStarted();await new Promise(resolve=>{releaseHistory=resolve;});}data={assignment,items:presentation.items,versions:[{version:1,responses:responses,result,submitted_at:"2026-12-24T10:00:00Z"}],events:[{action:"submitted",actor_id:null,created_at:"2026-12-24T10:00:00Z"}]};}
  else if(path===p+`/assignments/${assignment?.id}/rotate`){assert.equal(req.postDataJSON().expected_revision,assignment.link_revision);assert.equal(req.postDataJSON().expected_response_version,assignment.response_version);assignment={...assignment,status:"pending",link_revision:assignment.link_revision+1};data={assignment,capability:CAP};}
  else if(path===p+`/assignments/${assignment?.id}/revoke`){assert.equal(req.postDataJSON().expected_revision,assignment.link_revision);assert.equal(req.postDataJSON().expected_response_version,assignment.response_version);assignment={...assignment,status:"revoked",link_revision:assignment.link_revision+1};data={assignment};}
  else if(path==="/psychometric/candidate/view")data={...presentation,assignment_id:assignment.id};
  else if(path==="/psychometric/candidate/submit"){
   const b=req.postDataJSON();assert.equal(b.expected_version,0);assert.deepEqual(b.responses,responses);
   if(!submitAttempt){submitAttempt=b;return route.abort("failed");}assert.deepEqual(b,submitAttempt);assignment={...assignment,status:"completed",response_version:1};data={assignment_id:assignment.id,status:"completed",response_version:1};
  } else {status=404;}
  return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
 });
 try{
  await page.goto(url.href,{waitUntil:"domcontentloaded",timeout:30000});await page.evaluate(()=>sessionStorage.setItem("session","fictional-recruiter-token"));
  await page.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});await page.getByText("View requisition details").click();
  const panel=page.getByRole("region",{name:"Psychometric assignment"});await panel.getByRole("button",{name:"Load assessment templates"}).click();await panel.getByLabel("Assessment template").selectOption(TEMPLATE);
  assert.equal(await panel.getByLabel("Assessment type").isDisabled(),true);await panel.getByRole("button",{name:"Load APPLY candidates"}).click();await panel.getByLabel("Candidate",{exact:true}).selectOption(APP);
  await panel.getByRole("button",{name:"Assign selected assessment"}).click();const link=await panel.getByLabel("Assessment link (shown once)").inputValue();assert.ok(link.includes(`#token=${CAP}`));
  await page.goto(link,{waitUntil:"domcontentloaded",timeout:30000});
  await page.getByRole("heading",{name:"Psychometric assessment"}).waitFor();
  await page.getByText("Fictional demonstration scenario 1 for foundation; this is not a candidate assessment.").waitFor();assert.equal(new URL(page.url()).hash,"");
  assert.equal(await page.evaluate(cap=>Object.values(sessionStorage).includes(cap)||Object.values(localStorage).includes(cap),CAP),false);
  const questions=page.locator("form > fieldset > fieldset");
  assert.equal(await questions.count(),23);
  for(let i=0;i<10;i++) await questions.nth(i).getByLabel("Demonstration option C.").check();
  await questions.nth(10).getByLabel("2 — Disagree").check();
  for(let i=11;i<20;i++) await questions.nth(i).getByLabel("1 — Strongly disagree").check();
  for(let i=20;i<23;i++) await questions.nth(i).locator("textarea").fill("Fictional response");
  await page.getByRole("button",{name:"Submit assessment"}).click();await page.getByText("Your submission could not be confirmed.",{exact:false}).waitFor();
  await page.getByRole("button",{name:"Retry same submission"}).click();await page.getByRole("heading",{name:"Assessment received"}).waitFor();assert.equal(await page.getByText("Core index",{exact:false}).count(),0);
  await page.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});await page.getByText("View requisition details").click();
  await panel.getByRole("button",{name:"Load APPLY candidates"}).click();await panel.getByLabel("Candidate",{exact:true}).selectOption(APP);
  await panel.getByRole("button",{name:"Load assignment history"}).click();await panel.getByText(/completed; FICTIONAL DEMONSTRATION ONLY; NOT VALIDATED; NOT FOR HIRING; integrated, foundation; template version 1/).waitFor();
  const reports=panel.getByRole("region",{name:"Psychometric assessments"});await reports.getByRole("button",{name:"Load psychometric assessments"}).click();await reports.getByText("Core index: 66.67",{exact:false}).waitFor();await reports.getByText("Fictional demonstration only; not validated; not for hiring.").waitFor();await reports.getByText("Demonstration Judge item: 2",{exact:false}).waitFor();await reports.getByRole("button",{name:"View response and audit history"}).click();await reports.getByRole("heading",{name:"Audit history"}).waitFor();
  // A pending history response must not return after the parent temporarily
  // disables the candidate view and then becomes available again.
  holdHistory=true;holdTemplates=true;
  const historyPending=new Promise(resolve=>{historyStarted=resolve;});
  const templatesPending=new Promise(resolve=>{templatesStarted=resolve;});
  await reports.getByRole("button",{name:"View response and audit history"}).click();await historyPending;
  await panel.getByRole("button",{name:"Load assessment templates"}).click();await templatesPending;
  assert.equal(await reports.getByRole("heading",{name:"Audit history"}).count(),0);
  holdTemplates=false;releaseTemplates();
  await panel.getByRole("button",{name:"Load assessment templates"}).waitFor({state:"visible"});
  await page.waitForFunction(()=>!document.querySelector('[aria-label="Psychometric assessments"] button')?.disabled);
  holdHistory=false;releaseHistory();
  await reports.getByRole("button",{name:"Load psychometric assessments"}).click();await reports.getByText("Core index: 66.67",{exact:false}).waitFor();
  assert.equal(await reports.getByRole("heading",{name:"Audit history"}).count(),0);
  unavailable=true;await reports.getByRole("button",{name:"Load psychometric assessments"}).click();await reports.getByText("Psychometric assessments are disabled or unavailable.").waitFor();assert.equal(await reports.getByText("Core index: 66.67",{exact:false}).count(),0);assert.equal(await panel.getByLabel("Candidate",{exact:true}).inputValue(),APP);unavailable=false;
  await reports.getByRole("button",{name:"Load psychometric assessments"}).click();await reports.getByText("Core index: 66.67",{exact:false}).waitFor();
  await panel.getByRole("button",{name:/Reopen for another response/}).click();await panel.getByText("Previous responses remain unchanged",{exact:false}).waitFor();
  await panel.getByRole("button",{name:"Revoke assignment"}).click();await panel.getByText(/revoked; FICTIONAL DEMONSTRATION ONLY; NOT VALIDATED; NOT FOR HIRING; integrated, foundation; template version 1/).waitFor();
  // A lost response preserves the opaque request ID in memory; paging or
  // changing the candidate must not silently permit another assignment.
  await panel.getByRole("button",{name:"Load assessment templates"}).click();await panel.getByLabel("Assessment template").selectOption(TEMPLATE);failAssignment=true;
  await panel.getByRole("button",{name:"Assign selected assessment"}).click();await panel.getByText(/is unconfirmed/).waitFor();
  assert.ok(lostAssignmentId);await panel.getByText(`Assignment ${lostAssignmentId} is unconfirmed.`,{exact:false}).waitFor();
  assert.equal(await panel.getByRole("button",{name:"Assign selected assessment"}).isDisabled(),true);
  await panel.getByRole("button",{name:"Load APPLY candidates"}).click();await panel.getByLabel("Candidate",{exact:true}).selectOption(APP);
  await panel.getByText(`Assignment ${lostAssignmentId} is unconfirmed.`,{exact:false}).waitFor();assert.equal(await panel.getByRole("button",{name:"Assign selected assessment"}).isDisabled(),true);
  deny=true;await reports.getByRole("button",{name:"Load psychometric assessments"}).click();await panel.getByText("Candidate access is unavailable.",{exact:false}).waitFor();assert.equal(await panel.getByText("Fictional Candidate").count(),0);assert.equal(await panel.getByLabel("Assessment link (shown once)").count(),0);
  console.log("PASS: fictional assignment, same-ID retry, assessment history, delayed-response clearing, revocation and access denial");
 }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
