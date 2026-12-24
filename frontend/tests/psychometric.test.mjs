import assert from "node:assert/strict";
import { test, afterEach, mock } from "node:test";
import { viewPsychometricCandidate, submitPsychometricCandidate, listPsychometricTemplates, listPsychometricAssignments, rotatePsychometricCapability, revokePsychometricAssignment } from "../components/psychometricApi.js";

const id = n => `10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const client=id(1), job=id(2), assignment=id(3), candidate=id(4), template=id(5), requestId=id(6);
const secret="fictional-capability-abcdefghijklmnopqrstu123456";
const item={id:assignment,status:"pending",candidate_kind:"apply",candidate_id:candidate,template_id:template,template_version:1,template_kind:"integrated",layer:"foundation",response_version:0,link_revision:2,source_kind:"fictional_demo",source_version:"fictional-demo-v1"};
const json = (data,status=200) => new Response(JSON.stringify(data),{status});
afterEach(()=>mock.restoreAll());

test("candidate view and submission send capability only as bearer, use no-store and no referrer, and omit scoring keys",async()=>{
 const view={assignment_id:assignment,status:"pending",response_version:0,source_kind:"fictional_demo",items:[{id:"a",part:"A",stem:"Fictional situation?",options:[{id:"one",text:"One"},{id:"two",text:"Two"}]},{id:"b",part:"B",stem:"Fictional statement"},{id:"c",part:"C",stem:"Fictional reflection"}]};
 const fetch=mock.method(globalThis,"fetch",async (url,options)=>url.endsWith("/view")?json(view):json({assignment_id:assignment,status:"completed",response_version:1}));
 assert.deepEqual(await viewPsychometricCandidate(secret),view);
 const [url,opts]=fetch.mock.calls[0].arguments;
 assert.ok(!url.includes(secret));assert.equal(opts.headers.Authorization,`Bearer ${secret}`);assert.equal(opts.referrerPolicy,"no-referrer");assert.equal(opts.cache,"no-store");
 const responses=[{item_id:"a",value:"two"},{item_id:"b",value:3},{item_id:"c",value:"Fictional answer."}];
 await submitPsychometricCandidate(secret,assignment,requestId,0,responses);
 assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body),{request_id:requestId,expected_version:0,responses});
 assert.ok(!fetch.mock.calls[1].arguments[0].includes(secret));
 fetch.mock.mockImplementation(async()=>json({...view,items:[{...view.items[0],options:[{id:"one",text:"One",score:4},{id:"two",text:"Two"}]}]}));
 await assert.rejects(viewPsychometricCandidate(secret),/Invalid questionnaire option/);
 fetch.mock.mockImplementation(async()=>json({...view,items:[{...view.items[1],dimension:"secret mapping"}]}));
 await assert.rejects(viewPsychometricCandidate(secret),/Invalid questionnaire item/);
});

test("completed candidate view contains no questionnaire and malformed receipts fail closed",async()=>{
 const fetch=mock.method(globalThis,"fetch",async()=>json({assignment_id:assignment,status:"completed",response_version:1,source_kind:"fictional_demo"}));
 assert.equal((await viewPsychometricCandidate(secret)).status,"completed");
 fetch.mock.mockImplementation(async()=>json({assignment_id:assignment,status:"completed",response_version:0,source_kind:"fictional_demo"}));
 await assert.rejects(viewPsychometricCandidate(secret),/Invalid completed/);
 fetch.mock.mockImplementation(async()=>json({assignment_id:assignment,status:"completed",response_version:1,source_kind:"fictional_demo",items:[{id:"leak"}]}));
 await assert.rejects(viewPsychometricCandidate(secret),/Invalid completed/);
 fetch.mock.mockImplementation(async()=>json({assignment_id:id(99),status:"completed",response_version:1}));
 await assert.rejects(submitPsychometricCandidate(secret,assignment,requestId,0,[{item_id:"a",value:"one"}]),/could not be confirmed/);
});

test("recruiter reads are scoped and capability rotation/revocation use expected revisions",async()=>{
 const fetch=mock.method(globalThis,"fetch",async (url,opts)=>{
  if(url.endsWith("/templates"))return json({templates:[{id:template,kind:"integrated",label:"Fictional",version:1,layer:"foundation",source_kind:"fictional_demo",source_version:"fictional-demo-v1"}]});
  if(url.includes("?candidate_kind="))return json({assignments:[{...item,latest_result:null}]});
  if(url.endsWith("/rotate"))return json({assignment:{...item,link_revision:3},capability:secret});
  if(url.endsWith("/revoke"))return json({assignment:{...item,status:"revoked",link_revision:3}});
  return json({},404);
 });
 assert.equal((await listPsychometricTemplates(client,job,"fictional-recruiter-token")).length,1);
 assert.equal((await listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate)).length,1);
 assert.equal((await rotatePsychometricCapability(client,job,"fictional-recruiter-token",assignment,2,0)).assignment.link_revision,3);
 assert.deepEqual(JSON.parse(fetch.mock.calls[2].arguments[1].body),{expected_revision:2,expected_response_version:0});
 assert.equal((await revokePsychometricAssignment(client,job,"fictional-recruiter-token",assignment,2,0)).status,"revoked");
 assert.deepEqual(JSON.parse(fetch.mock.calls[3].arguments[1].body),{expected_revision:2,expected_response_version:0});
 fetch.mock.mockImplementation(async()=>json({assignments:[{...item,candidate_id:id(99)}]}));
 await assert.rejects(listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate),/Invalid assignments/);
});

test("assessment results must match the assignment's frozen layer, kind, and source",async()=>{
 const {createRequire} = await import("node:module");
 const require = createRequire(import.meta.url);
 const {demoLeadership} = require("./psychometricFixture.cjs");
 const completed={...item,status:"completed",response_version:1,template_kind:"leadership",latest_result:demoLeadership};
 const fetch=mock.method(globalThis,"fetch",async()=>json({assignments:[completed]}));
 assert.equal((await listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate))[0].latest_result.leadership.core_index,66.67);
 fetch.mock.mockImplementation(async()=>json({assignments:[{...completed,response_version:0,latest_result:null}]}));
 await assert.rejects(listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate),/Invalid assignments/);
 fetch.mock.mockImplementation(async()=>json({assignments:[{...completed,layer:"executive"}]}));
 await assert.rejects(listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate),/Invalid assignments/);
 fetch.mock.mockImplementation(async()=>json({assignments:[{...completed,template_kind:"integrated"}]}));
 await assert.rejects(listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate),/Invalid assignments/);
 fetch.mock.mockImplementation(async()=>json({assignments:[{...completed,source_kind:"authorized_private"}]}));
 await assert.rejects(listPsychometricAssignments(client,job,"fictional-recruiter-token","apply",candidate),/Invalid assignments/);
});
