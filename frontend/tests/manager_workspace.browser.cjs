// Fictional records only. All fetch/XHR traffic is intercepted and external requests are blocked.
const assert=require("node:assert/strict");
const {chromium}=require("playwright");
const id=n=>`10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const CLIENT=id(1),JOB=id(2),OWNER=id(3),MANAGER=id(4),APP=id(5),HUNT=id(6),RELEASE=id(7),ASSESSMENT=id(8);
const OWNER_TOKEN="fictional-owner-token",MANAGER_TOKEN="fictional-manager-token",secret="A".repeat(43);
const framework={competencies:[{name:"Fictional competency",description:"Fictional definition",weight:100}]};
const questionnaire={questions:[{competency_name:"Fictional competency",question:"Describe a fictional project.",evaluation_guidance:"Fictional guidance"}]};
const job={id:JOB,client_id:CLIENT,owner_id:OWNER,title:"Fictional job",location:"Fictional location",status:"Active",competency_framework:framework,competency_revision:1,competency_approved_at:"2026-12-23T10:00:00Z",competency_approved_by:OWNER,screening_questionnaire:questionnaire,screening_revision:1,screening_competency_revision:1,screening_approved_at:"2026-12-23T10:00:00Z",screening_approved_by:OWNER};
const assessment={assessment_id:ASSESSMENT,model_id:"fictional-mock-only",competency_revision:1,framework,assessment_result:{competencies:[{competency_name:"Fictional competency",score:80,rationale:"Fictional rationale",evidence:[{source:"cv",question_id:null,quote:"Fictional evidence"}],missing_evidence:[]}]},overall_score:80,coverage:100,overrides:[{competency_name:"Fictional competency",score:75,event_id:1}],adjusted_overall_score:75,adjusted_coverage:100};
const release={client_id:CLIENT,job_id:JOB,version:1,release_id:RELEASE,released_by:OWNER,released_at:"2026-12-24T10:00:00Z",draft_revision:1,note:"Fictional shortlist note",items:[{kind:"apply",id:APP,label:"Fictional applicant",note:"",assessment},{kind:"hunt",id:HUNT,label:"Fictional profile",note:"",assessment:null}]};
async function main(){
 const url=new URL(process.env.TEST_URL||"http://127.0.0.1:13090");if(url.protocol!=="http:"||!["127.0.0.1","localhost"].includes(url.hostname)||url.username||url.password)throw Error("Loopback frontend required");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const ownerPage=await browser.newPage(),managerPage=await browser.newPage();ownerPage.setDefaultTimeout(12000);managerPage.setDefaultTimeout(12000);
 let invitation=null,records=[],events=[],revoked=false,failFeedback=true,commit503=true,loseInvitation=true,firstLostId=null,capturedGateClosed=false,failOwnerRevoke=false,failMetadataRevoke=false,jobStatus="Active",unexpected=[],offboardingFail=true,offboardingRequest=null;
 async function routes(page){
  await page.route("**/*",route=>{const req=route.request();return new URL(req.url()).origin===url.origin&&!['fetch','xhr'].includes(req.resourceType())?route.continue():route.abort();});
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//,async route=>{
   const req=route.request(),path=new URL(req.url()).pathname,method=req.method(),auth=req.headers().authorization||"",base=`/clients/${CLIENT}/jobs/${JOB}`;
   if(method==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,PUT,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
   let data={},status=200;
   if(path==="/session"&&method==="POST"){const body=req.postDataJSON();assert.equal(body.email,"manager@example.test");assert.equal(body.password,"fictional password");data={access_token:MANAGER_TOKEN};}
   else if(path==="/logout"&&method==="POST"){assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);data={};}
   else if(path==="/recruiter/setup"&&method==="GET"&&auth===`Bearer ${OWNER_TOKEN}`)data={setup:null};
   else if(path==="/clients"&&auth===`Bearer ${OWNER_TOKEN}`)data=[{id:CLIENT,name:"Fictional client"}];
   else if(path===`/clients/${CLIENT}/jobs`&&auth===`Bearer ${OWNER_TOKEN}`)data=[{...job,status:jobStatus}];
   else if(path===base+"/shortlist/releases"&&method==="GET")data={releases:[{version:1,release_id:RELEASE,released_at:release.released_at,released_by:OWNER,draft_revision:1}],has_more:false};
   else if(path===base+"/shortlist/releases/1"){if(capturedGateClosed){status=503;data={detail:"Unavailable"};}else data=release;}
   else if(path===base+"/manager-invitations"&&method==="POST"){
    assert.equal(auth,`Bearer ${OWNER_TOKEN}`);const body=req.postDataJSON();assert.equal(body.version,1);assert.equal(body.manager_id,MANAGER);
    if(commit503){commit503=false;invitation={id:body.invite_id,client_id:CLIENT,job_id:JOB,owner_id:OWNER,manager_id:MANAGER,version:1,state:"pending",revision:1,created_at:"2026-12-24T10:00:00Z",expires_at:"2026-12-24T10:15:00Z"};return route.fulfill({status:503,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify({detail:"Unavailable"})});}if(loseInvitation){loseInvitation=false;firstLostId=body.invite_id;return route.abort("failed");}assert.notEqual(body.invite_id,firstLostId);if(invitation&&invitation.state!=="revoked"){return route.fulfill({status:409,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify({detail:"Conflict"})});}
    invitation={id:body.invite_id,client_id:CLIENT,job_id:JOB,owner_id:OWNER,manager_id:MANAGER,version:1,state:"pending",revision:1,created_at:"2026-12-24T10:00:00Z",expires_at:"2026-12-24T10:15:00Z"};revoked=false;
    events=[{id:1,invitation_id:invitation.id,action:"invited",actor_id:OWNER,candidate_kind:null,candidate_id:null,revision:null,created_at:invitation.created_at}];data={invitation,code:`${invitation.id}.${secret}`};
   }else if(path===base+"/manager-invitations"&&method==="GET"){assert.equal(auth,`Bearer ${OWNER_TOKEN}`);data={items:invitation?[invitation]:[]};}
   else if(invitation&&path===base+`/manager-invitations/${invitation.id}/revoke`&&method==="POST"){
    assert.equal(auth,`Bearer ${OWNER_TOKEN}`);const body=req.postDataJSON();assert.equal(body.expected_revision,invitation.revision);assert.ok(body.request_id);if((capturedGateClosed&&failMetadataRevoke)||(!capturedGateClosed&&failOwnerRevoke)){if(capturedGateClosed)failMetadataRevoke=false;else failOwnerRevoke=false;assert.equal(invitation.state,"pending");assert.equal(invitation.revision,1);invitation={...invitation,state:"active",revision:2};return route.fulfill({status:409,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify({detail:"Conflict"})});}invitation={...invitation,state:"revoked",revision:invitation.revision+1};revoked=true;events.push({id:4,invitation_id:invitation.id,action:"revoked",actor_id:OWNER,candidate_kind:null,candidate_id:null,revision:null,created_at:"2026-12-24T10:04:00Z"});data=invitation;
   }else if(path===base+"/manager-feedback"){assert.equal(auth,`Bearer ${OWNER_TOKEN}`);data={items:records};}
   else if(path===base+"/manager-history"){assert.equal(auth,`Bearer ${OWNER_TOKEN}`);data={events};}
   else if(path===base+"/manager-offboarding"&&method==="GET"){assert.equal(auth,`Bearer ${OWNER_TOKEN}`);data={items:invitation&&!offboardingRequest?[{id:invitation.id,state:invitation.state,revision:invitation.revision}]:[],has_more:false};}
   else if(invitation&&path===base+`/manager-offboarding/${invitation.id}/revoke`&&method==="POST"){
    assert.equal(auth,`Bearer ${OWNER_TOKEN}`);const body=req.postDataJSON();assert.equal(body.expected_revision,2);
    if(offboardingFail){offboardingFail=false;offboardingRequest=body.request_id;invitation={...invitation,state:"revoked",revision:3};status=503;data={detail:"Unavailable"};return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)});}
    assert.equal(body.request_id,offboardingRequest);data={id:invitation.id,state:"revoked",revision:3};
   }
   else if(path==="/manager/invitations/redeem"&&method==="POST"){
    assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);assert.equal(req.postDataJSON().code,`${invitation.id}.${secret}`);invitation={...invitation,state:"active",revision:2};events.push({id:2,invitation_id:invitation.id,action:"accepted",actor_id:MANAGER,candidate_kind:null,candidate_id:null,revision:null,created_at:"2026-12-24T10:01:00Z"});data=invitation;
   }else if(path==="/manager/grants"&&method==="GET"){assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);data={items:!invitation||revoked?[]:[invitation]};}
   else if(invitation&&path===`/manager/grants/${invitation.id}`&&method==="GET"){
    assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);if(revoked){status=404;data={detail:"Unavailable"};}else data={access:invitation,release};
   }else if(invitation&&path===`/manager/grants/${invitation.id}/export`&&method==="GET"){
    assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);const format=new URL(req.url()).searchParams.get("format");assert.ok(["pdf","xlsx"].includes(format));
    if(revoked){status=404;data={detail:"Unavailable"};}else return route.fulfill({status:200,contentType:format==="pdf"?"application/pdf":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers:{"access-control-allow-origin":"*"},body:"fictional mocked export"});
   }else if(invitation&&path===`/manager/grants/${invitation.id}/feedback`&&method==="GET"){
    assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);if(revoked){status=404;data={detail:"Unavailable"};}else data={items:records};
   }else if(invitation&&path===`/manager/grants/${invitation.id}/feedback`&&method==="POST"){
    assert.equal(auth,`Bearer ${MANAGER_TOKEN}`);const body=req.postDataJSON();assert.deepEqual(Object.keys(body).sort(),["candidate_id","candidate_kind","concerns","expected_revision","questions","request_id","strengths"].sort());assert.equal(body.candidate_id,APP);assert.equal(body.strengths,"Fictional feedback");assert.equal(body.expected_revision,0);
    if(failFeedback){failFeedback=false;records=[{invitation_id:invitation.id,candidate_kind:body.candidate_kind,candidate_id:body.candidate_id,revision:1,request_id:body.request_id,strengths:body.strengths,concerns:body.concerns,questions:body.questions,actor_id:MANAGER,created_at:"2026-12-24T10:02:00Z"}];events.push({id:3,invitation_id:invitation.id,action:"feedback",actor_id:MANAGER,candidate_kind:"apply",candidate_id:APP,revision:1,created_at:"2026-12-24T10:02:00Z"});return route.abort("failed");}
    assert.equal(body.request_id,records[0].request_id);data=records[0];
   }else if(path.endsWith("/application-link")){status=404;data={detail:"Unavailable"};}
   else{unexpected.push(`${method} ${path}`);status=404;data={detail:"Unavailable"};}
   return route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)}).catch(()=>{});
  });
 }
 try{
  await Promise.all([routes(ownerPage),routes(managerPage)]);
  await ownerPage.goto(url.href,{waitUntil:"domcontentloaded",timeout:30000});await ownerPage.evaluate(t=>sessionStorage.setItem("session",t),OWNER_TOKEN);
  await ownerPage.goto(new URL("/workspace",url).href,{waitUntil:"domcontentloaded",timeout:30000});await ownerPage.getByText("View requisition details").click();
  const shortlist=ownerPage.getByRole("region",{name:"Shortlist management"});await shortlist.getByRole("button",{name:"Load released versions"}).click();await shortlist.getByRole("button",{name:/View version 1/}).click();
  const ownerPanel=shortlist.getByRole("region",{name:"Manager assignments"});await ownerPanel.getByLabel("Fictional manager Auth user ID").fill(MANAGER);await ownerPanel.getByRole("button",{name:"Prepare local invitation"}).click();
  const uncertainId=invitation.id;await shortlist.getByText("Shortlist service is unavailable",{exact:false}).waitFor();await ownerPage.reload({waitUntil:"domcontentloaded"});await ownerPage.getByText("View requisition details").click();
  let recovery=shortlist.getByRole("region",{name:"Manager access controls"});await recovery.getByText(`Invitation ${uncertainId} for version 1 is unconfirmed`,{exact:false}).waitFor();assert.equal(await ownerPage.evaluate(s=>JSON.stringify(sessionStorage).includes(s),secret),false);await recovery.getByRole("button",{name:"Load manager access metadata"}).click();await recovery.getByText(`Invitation ${uncertainId}; Manager`,{exact:false}).waitFor();await recovery.getByRole("button",{name:"Revoke manager access"}).click();await recovery.getByText("This invitation/access grant was revoked.").waitFor();
  // A previously assigned grant is still discoverable and revocable after a job closes.
  invitation={...invitation,id:id(89),state:"active",revision:2};revoked=false;jobStatus="Draft";await ownerPage.reload({waitUntil:"domcontentloaded"});await ownerPage.getByText("View requisition details").click();
  if(process.env.TEST_MANAGER_OFFBOARDING==="true"){const offboard=ownerPage.getByRole("region",{name:"Manager offboarding recovery"});await offboard.getByLabel("Offboarding release version").fill("1");await offboard.getByRole("button",{name:"Load offboarding metadata"}).click();await offboard.getByText(`Invitation ${id(89)}; active; revision 2.`,{exact:false}).waitFor();}
  recovery=ownerPage.getByRole("region",{name:"Manager access controls"});await recovery.getByLabel("Released version").fill("1");await recovery.getByRole("button",{name:"Load manager access metadata"}).click();await recovery.getByText(`Invitation ${id(89)}; Manager`,{exact:false}).waitFor();assert.equal(await recovery.getByText("Fictional evidence",{exact:false}).count(),0);await recovery.getByRole("button",{name:"Revoke manager access"}).click();await recovery.getByText("This invitation/access grant was revoked.").waitFor();
  invitation=null;jobStatus="Active";await ownerPage.reload({waitUntil:"domcontentloaded"});await ownerPage.getByText("View requisition details").click();await shortlist.getByRole("button",{name:"Load released versions"}).click();await shortlist.getByRole("button",{name:/View version 1/}).click();await ownerPanel.getByLabel("Fictional manager Auth user ID").fill(MANAGER);await ownerPanel.getByRole("button",{name:"Prepare local invitation"}).click();
  await ownerPanel.getByText("Its code cannot be recovered",{exact:false}).waitFor();await ownerPanel.getByRole("button",{name:"Load access history"}).click();await ownerPanel.getByText("No manager access assigned.").waitFor();
  await ownerPanel.getByRole("button",{name:"Acknowledge and allow a new invitation"}).click();await ownerPanel.getByText("earlier request may still create a pending invitation",{exact:false}).waitFor();await ownerPanel.getByRole("button",{name:"Prepare local invitation"}).click();
  const input=ownerPanel.getByLabel("Fictional local invitation code (shown once)");await input.waitFor();const proof=await input.inputValue();assert.equal(proof,`${invitation.id}.${secret}`);assert.equal(await ownerPage.evaluate(p=>JSON.stringify(sessionStorage).includes(p),proof),false);
  await ownerPanel.getByRole("button",{name:"Prepare local invitation"}).click();await ownerPanel.getByText("An invitation or access grant may already exist.",{exact:false}).waitFor();await ownerPanel.getByRole("button",{name:"Acknowledge and allow a new invitation"}).click();
  await managerPage.goto(new URL("/manager",url).href,{waitUntil:"domcontentloaded",timeout:30000});await managerPage.getByLabel("Fictional local email").fill("manager@example.test");await managerPage.getByLabel("Password").fill("fictional password");await managerPage.getByRole("button",{name:"Sign in"}).click();
  await managerPage.getByLabel("Invitation code").fill(proof);await managerPage.getByRole("button",{name:"Redeem invitation"}).click();await managerPage.getByRole("button",{name:"Load assigned releases"}).click();await managerPage.getByRole("button",{name:"Open assigned release"}).click();
  const assigned=managerPage.getByRole("region",{name:"Assigned release"});await assigned.getByText("Assigned shortlist version 1").waitFor();await assigned.getByRole("checkbox",{name:"APPLY: Fictional applicant",exact:true}).check();await assigned.getByRole("checkbox",{name:"HUNT: Fictional profile (unverified profile title)",exact:true}).check();
  await assigned.getByText("Separately attributed interviewer scorecards are not included in this release or its PDF and Excel exports.").waitFor();
  const table=assigned.getByRole("table",{name:"Comparison of captured release evidence"});await table.getByText("Original AI score: 80 / 100",{exact:false}).waitFor();await table.getByText("Recruiter-adjusted score: 75 / 100",{exact:false}).waitFor();await table.getByText("Fictional evidence",{exact:false}).waitFor();await table.getByText("No captured assessment",{exact:false}).waitFor();
  for(const [label,extension] of [["Download assigned version as PDF","pdf"],["Download assigned version as Excel","xlsx"]]) {const [file]=await Promise.all([managerPage.waitForEvent("download"),assigned.getByRole("button",{name:label}).click()]);assert.equal(file.suggestedFilename(),`shortlist-v1.${extension}`);}
  const form=assigned.getByRole("region",{name:"Manager feedback"});await form.getByLabel("Candidate").selectOption(`apply:${APP}`);await form.getByLabel("Strengths").fill("Fictional feedback");await form.getByRole("button",{name:"Submit feedback"}).click();await managerPage.getByText("Feedback could not be confirmed",{exact:false}).waitFor();await form.getByRole("button",{name:"Retry same feedback"}).click();await managerPage.getByText("Feedback saved as a separate version",{exact:false}).waitFor();
  assert.equal(await managerPage.evaluate(t=>JSON.stringify(sessionStorage).includes(t),MANAGER_TOKEN),false);assert.equal(await managerPage.evaluate(p=>JSON.stringify(localStorage).includes(p),proof),false);
  await ownerPanel.getByRole("button",{name:"Load manager feedback"}).click();await ownerPanel.getByText("Fictional feedback",{exact:false}).waitFor();await ownerPanel.getByRole("button",{name:"Load manager audit history"}).click();await ownerPanel.getByText("feedback; actor",{exact:false}).waitFor();
  await ownerPanel.getByRole("button",{name:"Load access history"}).click();await ownerPanel.getByRole("button",{name:"Revoke access"}).click();await ownerPanel.getByText("This invitation/access grant was revoked.").waitFor();
  await assigned.getByRole("button",{name:"Download assigned version as PDF"}).click();await managerPage.getByText("Manager access is unavailable",{exact:false}).waitFor();assert.equal(await managerPage.getByRole("region",{name:"Assigned release"}).count(),0);
  if(process.env.TEST_MANAGER_OFFBOARDING==="true"){
   invitation={...invitation,id:id(92),state:"active",revision:2};
   const offboard=ownerPage.getByRole("region",{name:"Manager offboarding recovery"});
   await offboard.getByLabel("Offboarding release version").fill("1");await offboard.getByRole("button",{name:"Load offboarding metadata"}).click();
   await offboard.getByText(`Invitation ${id(92)}; active; revision 2.`,{exact:false}).waitFor();
   assert.equal(await offboard.getByText(MANAGER,{exact:false}).count(),0);
   await offboard.getByRole("button",{name:"Revoke opaque manager access"}).click();await offboard.getByText("Revocation could not be confirmed.",{exact:false}).waitFor();
   assert.equal(await offboard.getByText(`Invitation ${id(92)}; active; revision 2.`,{exact:false}).count(),0);
   await offboard.getByRole("button",{name:"Load offboarding metadata"}).click();await offboard.getByText("No access records on this page.").waitFor();
   await offboard.getByRole("button",{name:"Retry same offboarding revocation"}).click();await offboard.getByText("Manager access revoked.").waitFor();
  }
  // A capture-domain gate may close after issuance. Metadata-only controls must
  // remain available without opening or leaking the protected release.
  invitation={...invitation,id:id(90),state:"pending",revision:1};revoked=false;capturedGateClosed=true;failMetadataRevoke=true;
  await shortlist.getByRole("button",{name:/View version 1/}).click();await shortlist.getByText("Shortlist service is unavailable",{exact:false}).waitFor();
  const controls=shortlist.getByRole("region",{name:"Manager access controls"});await controls.getByLabel("Released version").fill("1");await controls.getByRole("button",{name:"Load manager access metadata"}).click();
  await controls.getByText(`Manager ${MANAGER}`,{exact:false}).waitFor();assert.equal(await controls.getByText("Fictional evidence",{exact:false}).count(),0);await controls.getByRole("button",{name:"Revoke manager access"}).click();await controls.getByText("Access changed before revocation.",{exact:false}).waitFor();await controls.getByRole("button",{name:"Load manager access metadata"}).click();await controls.getByRole("button",{name:"Revoke manager access"}).click();await controls.getByText("This invitation/access grant was revoked.").waitFor();
  // The snapshot-mounted controls recover from the same pending→active race.
  invitation={...invitation,id:id(91),state:"pending",revision:1};capturedGateClosed=false;failOwnerRevoke=true;await ownerPage.reload({waitUntil:"domcontentloaded"});await ownerPage.getByText("View requisition details").click();await shortlist.getByRole("button",{name:"Load released versions"}).click();await shortlist.getByRole("button",{name:/View version 1/}).click();await ownerPanel.getByRole("button",{name:"Load access history"}).click();await ownerPanel.getByRole("button",{name:"Revoke access"}).click();await ownerPanel.getByText("Access changed before revocation.",{exact:false}).waitFor();await ownerPanel.getByRole("button",{name:"Load access history"}).click();await ownerPanel.getByRole("button",{name:"Revoke access"}).click();await ownerPanel.getByText("This invitation/access grant was revoked.").waitFor();
  assert.deepEqual(unexpected,[]);console.log("PASS: fictional manager invitation, authenticated assigned-version comparison, retry, feedback, audit, revocation and access clearing");
 }finally{await Promise.all([ownerPage.close(),managerPage.close()]);await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
