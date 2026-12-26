import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { createManagerInvitation, downloadManagerRelease, feedbackInput, getManagerGrant, listGrantFeedback, listManagerGrants, listManagerHistory, listManagerInvitations, listManagerOffboarding, listOwnerManagerFeedback, managerUiAllowed, redeemManagerInvitation, revokeManagerInvitation, revokeManagerOffboarding, submitManagerFeedback, validManagerCode } from "../components/managerApi.js";

const uuid = n => `10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const client=uuid(1),job=uuid(2),owner=uuid(3),manager=uuid(4),invite=uuid(5),candidate=uuid(6),releaseId=uuid(7),requestId=uuid(8);
const code=`${invite}.${"A".repeat(43)}`;
const access={id:invite,client_id:client,job_id:job,version:1,owner_id:owner,manager_id:manager,state:"pending",revision:1,created_at:"2026-12-24T10:00:00Z",expires_at:"2026-12-24T10:15:00Z"};
const active={...access,state:"active",revision:2};
const feedback={invitation_id:invite,candidate_kind:"apply",candidate_id:candidate,revision:1,request_id:requestId,strengths:"Fictional strength",concerns:"",questions:"",actor_id:manager,created_at:"2026-12-24T10:10:00Z"};
const release={client_id:client,job_id:job,version:1,release_id:releaseId,released_by:owner,released_at:"2026-12-24T09:00:00Z",draft_revision:1,note:"",items:[{kind:"apply",id:candidate,label:"Fictional candidate",note:"",assessment:null}]};
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json"}});
afterEach(()=>mock.restoreAll());

test("manager UI is opt-in and confined to local HTTP origins",()=>{
  const local={href:"http://127.0.0.1:13001/manager"};
  assert.equal(managerUiAllowed(local,false,"http://127.0.0.1:18080",false),false);
  assert.equal(managerUiAllowed(local,true,"http://127.0.0.1:18080",false),true);
  for(const [front,api,staged] of [[{href:"https://example.test/manager"},"http://127.0.0.1:18080",false],[local,"https://example.test",false],[local,"http://127.0.0.1:18080/proxy",false],[local,"http://127.0.0.1:18080",true]])assert.equal(managerUiAllowed(front,true,api,staged),false);
});

test("local invitation is bound to owner, job, manager and exact release",async()=>{
  const fetch=mock.method(globalThis,"fetch",async()=>json({invitation:access,code}));
  assert.equal((await createManagerInvitation(client,job,owner,1,manager,invite,"fictional-token")).code,code);
  const [url,options]=fetch.mock.calls[0].arguments;assert.ok(url.endsWith(`/clients/${client}/jobs/${job}/manager-invitations`));
  assert.deepEqual(JSON.parse(options.body),{invite_id:invite,manager_id:manager,version:1});
  assert.equal(options.headers.Authorization,"Bearer fictional-token");assert.equal(options.cache,"no-store");
  for(const bad of [{invitation:{...access,owner_id:manager},code},{invitation:{...access,version:2},code},{invitation:access,code:`${uuid(99)}.${"A".repeat(43)}`},{invitation:access,code:"bad"}]){fetch.mock.mockImplementation(async()=>json(bad));await assert.rejects(createManagerInvitation(client,job,owner,1,manager,invite,"fictional-token"));}
  assert.equal(validManagerCode(code),true);assert.equal(validManagerCode(code+"x"),false);
});

test("owner lists and revokes only the scoped invitation and can inspect feedback and audit",async()=>{
  const event={id:1,invitation_id:invite,action:"feedback",actor_id:manager,candidate_kind:"apply",candidate_id:candidate,revision:1,created_at:feedback.created_at};
  const fetch=mock.method(globalThis,"fetch",async url=>url.includes("manager-history")?json({events:[event]}):url.includes("manager-feedback")?json({items:[feedback]}):url.endsWith("/revoke")?json({...active,state:"revoked",revision:3}):json({items:[active]}));
  assert.equal((await listManagerInvitations(client,job,owner,1,"token"))[0].manager_id,manager);
  assert.equal((await revokeManagerInvitation(client,job,owner,1,active,requestId,"token")).state,"revoked");
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body),{expected_revision:2,request_id:requestId});
  assert.equal((await listOwnerManagerFeedback(client,job,1,"token"))[0].strengths,"Fictional strength");
  assert.equal((await listManagerHistory(client,job,1,"token"))[0].action,"feedback");
  fetch.mock.mockImplementation(async()=>json({items:[{...active,client_id:uuid(99)}]}));
  await assert.rejects(listManagerInvitations(client,job,owner,1,"token"),/Invalid manager/);
});

test("opaque offboarding keeps only bounded metadata and binds revocation receipts",async()=>{
  const row={id:invite,state:"active",revision:2};
  const fetch=mock.method(globalThis,"fetch",async url=>url.endsWith("/revoke")?json({...row,state:"revoked",revision:3}):json({items:[row],has_more:false}));
  assert.deepEqual((await listManagerOffboarding(client,job,1,0,"token")).items,[row]);
  assert.equal((await revokeManagerOffboarding(client,job,row,requestId,"token")).state,"revoked");
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body),{expected_revision:2,request_id:requestId});
  fetch.mock.mockImplementation(async()=>json({items:[{...row,manager_id:manager}],has_more:false}));
  await assert.rejects(listManagerOffboarding(client,job,1,0,"token"),/Invalid/);
  fetch.mock.mockImplementation(async()=>json({items:[row,row],has_more:false}));
  await assert.rejects(listManagerOffboarding(client,job,1,0,"token"),/Invalid/);
  fetch.mock.mockImplementation(async()=>json({...row,state:"revoked",revision:4}));
  await assert.rejects(revokeManagerOffboarding(client,job,row,requestId,"token"),/confirmed/);
  fetch.mock.mockImplementation(async()=>json({detail:"Unavailable"},403));
  await assert.rejects(listManagerOffboarding(client,job,1,0,"token"),error=>error.status===403);
  await assert.rejects(revokeManagerOffboarding(client,job,{...row,state:"revoked"},requestId,"token"),/Invalid/);
});

test("manager only receives an assigned release and its separate feedback history",async()=>{
  const fetch=mock.method(globalThis,"fetch",async url=>url.endsWith("/redeem")?json(active):url.endsWith("/grants")?json({items:[active]}):url.endsWith("/feedback")?json({items:[feedback]}):json({access:active,release}));
  assert.equal((await redeemManagerInvitation(code,"token")).id,invite);
  assert.equal((await listManagerGrants("token"))[0].version,1);
  assert.equal((await getManagerGrant(invite,"token")).release.items[0].assessment,null);
  assert.equal((await listGrantFeedback(active,"token"))[0].actor_id,manager);
  fetch.mock.mockImplementation(async()=>json({access:active,release:{...release,released_by:manager}}));
  await assert.rejects(getManagerGrant(invite,"token"),/owner/);
  fetch.mock.mockImplementation(async()=>json({access:active,release:{...release,version:2}}));
  await assert.rejects(getManagerGrant(invite,"token"),/Invalid/);
});

test("manager export uses only an active assigned grant and a bounded supported response",async()=>{
  const fetch=mock.method(globalThis,"fetch",async()=>new Response("fictional pdf",{headers:{"content-type":"application/pdf"}}));
  assert.equal(await (await downloadManagerRelease(active,"pdf","fictional-token")).text(),"fictional pdf");
  const [url,options]=fetch.mock.calls[0].arguments;
  assert.ok(url.endsWith(`/manager/grants/${invite}/export?format=pdf`));
  assert.equal(options.headers.Authorization,"Bearer fictional-token");
  assert.equal(options.cache,"no-store");
  await assert.rejects(downloadManagerRelease({...active,state:"revoked"},"pdf","fictional-token"));
  await assert.rejects(downloadManagerRelease(active,"html","fictional-token"));
  assert.equal(fetch.mock.callCount(),1);
  fetch.mock.mockImplementation(async()=>new Response("wrong",{headers:{"content-type":"text/html"}}));
  await assert.rejects(downloadManagerRelease(active,"pdf","fictional-token"),/Invalid shortlist export/);
});

test("feedback is bounded, versioned, idempotent and never contains a decision",async()=>{
  const body={request_id:requestId,expected_revision:0,candidate_kind:"apply",candidate_id:candidate,strengths:"Fictional strength",concerns:"",questions:""};
  const fetch=mock.method(globalThis,"fetch",async()=>json(feedback));
  assert.equal((await submitManagerFeedback(active,body,"token")).revision,1);
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body),body);
  for(const bad of [{...body,strengths:"\u202e"},{...body,strengths:" ",concerns:"\n",questions:"\t"},{...body,strengths:"x".repeat(2001)},{...body,expected_revision:-1}])assert.throws(()=>feedbackInput(bad));
  fetch.mock.mockImplementation(async()=>json({...feedback,candidate_id:uuid(99)}));
  await assert.rejects(submitManagerFeedback(active,body,"token"),/Invalid/);
  fetch.mock.mockImplementation(async()=>json({detail:"Unavailable"},403));
  await assert.rejects(submitManagerFeedback(active,body,"token"),error=>error.status===403);
});
