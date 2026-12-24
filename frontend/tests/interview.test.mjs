import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { spawnSync } from "node:child_process";
import { createInterview, getInterview, getInterviewHistory, listInterviews, updateInterview, validateInterview } from "../components/interviewApi.js";

const id = n => `10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const client=id(1), job=id(2), owner=id(3), candidate=id(4), interview=id(5), question=id(6), requestId=id(7);
const framework={competencies:[{name:"Fictional competency",description:"Fictional description",weight:100}]};
const guide=[{id:question,competency_name:"Fictional competency",question:"Describe a fictional project."}];
const record={id:interview,candidate_kind:"apply",candidate_id:candidate,status:"scheduled",revision:1,scheduled_at:"2026-12-29T10:00:45+00:00",duration_minutes:60,interviewer_name:"Fictional interviewer",notes:"",questions:guide,answers:[],evaluations:[],framework_revision:1,framework,framework_approved_by:owner,framework_approved_at:"2026-12-01T10:00:00Z",created_by:owner,created_at:"2026-12-24T10:00:00Z",updated_by:owner,updated_at:"2026-12-24T10:00:00Z"};
const json=(value,status=200)=>new Response(JSON.stringify(value),{status});
afterEach(()=>mock.restoreAll());

test("schedule, list and read use authenticated scope, frozen guide and no external service",async()=>{
 const fetch=mock.method(globalThis,"fetch",async(_url,options)=>options.method==="POST"?json(record):json({interviews:[record],has_more:false}));
 const body={interview_id:interview,candidate_kind:"apply",candidate_id:candidate,expected_framework_revision:1,scheduled_at:record.scheduled_at,duration_minutes:60,interviewer_name:record.interviewer_name,questions:guide};
 assert.deepEqual(await createInterview(client,job,"fictional-token",body),record);
 const [url,options]=fetch.mock.calls[0].arguments;
 assert.ok(url.endsWith(`/clients/${client}/jobs/${job}/interviews`));assert.equal(options.headers.Authorization,"Bearer fictional-token");assert.equal(options.cache,"no-store");assert.deepEqual(JSON.parse(options.body),body);
 assert.deepEqual((await listInterviews(client,job,"fictional-token","apply",candidate)).interviews,[record]);
 fetch.mock.mockImplementation(async()=>json({...record,revision:2,status:"completed"}));
 assert.equal((await createInterview(client,job,"fictional-token",body)).revision,2);
 fetch.mock.mockImplementation(async()=>json({...record,candidate_id:id(999)}));
 await assert.rejects(getInterview(client,job,"fictional-token",interview,{kind:"apply",candidateId:candidate}),/scope/);
});

test("invalid provenance, mismatched candidate and unsupported ratings are refused",()=>{
 assert.throws(()=>validateInterview({...record,framework_approved_by:id(9)}),/provenance/);
 assert.throws(()=>validateInterview({...record,updated_by:id(9)}),/provenance/);
 assert.throws(()=>validateInterview({...record,updated_at:"2020-01-01T00:00:00Z"}),/provenance/);
 assert.throws(()=>validateInterview({...record,evaluations:[{competency_name:"Fictional competency",rating:80,evidence:"",note:""}]}),/evaluations/);
 assert.throws(()=>validateInterview({...record,answers:[{question_id:id(8),answer:"Fictional answer"}]}),/answers/);
 assert.throws(()=>validateInterview({...record,questions:[]}),/guide/);
 assert.throws(()=>validateInterview({...record,scheduled_at:"2026-12-29T10:00:00"}),/record/);
});

test("updates preserve explicit request id, stale-write revision and human evidence",async()=>{
 const body={request_id:requestId,expected_revision:1,status:"completed",scheduled_at:record.scheduled_at,duration_minutes:60,interviewer_name:record.interviewer_name,notes:"Fictional observation",answers:[{question_id:question,answer:"Fictional answer"}],evaluations:[{competency_name:"Fictional competency",rating:70,evidence:"Fictional example",note:"Human observation"}]};
 const result={...record,...body,revision:2};delete result.request_id;delete result.expected_revision;
 const fetch=mock.method(globalThis,"fetch",async()=>json(result));
 assert.equal((await updateInterview(client,job,"fictional-token",interview,body,{kind:"apply",candidateId:candidate})).revision,2);
 assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body),body);
 fetch.mock.mockImplementation(async()=>json({detail:"changed"},409));
 await assert.rejects(updateInterview(client,job,"fictional-token",interview,body,{kind:"apply",candidateId:candidate}),error=>error.status===409);
});

test("history refuses a changed captured guide or framework",async()=>{
 const event={revision:1,action:"created",actor_id:owner,created_at:record.created_at,record};
 const data={interview:record,versions:[event],has_more:false};
 const fetch=mock.method(globalThis,"fetch",async()=>json(data));
 assert.equal((await getInterviewHistory(client,job,"fictional-token",interview,{kind:"apply",candidateId:candidate})).versions.length,1);
 const changed=structuredClone(data);changed.versions[0].record=structuredClone(changed.versions[0].record);changed.versions[0].record.questions[0].question="Altered guide";fetch.mock.mockImplementation(async()=>json(changed));
 await assert.rejects(getInterviewHistory(client,job,"fictional-token",interview,{kind:"apply",candidateId:candidate}),/history changed/);
});

test("local scheduling rejects daylight-saving gaps and folds and preserves unchanged instants",()=>{
 const script=`import {localInterviewInput,utcInterviewInstant,interviewEditInstant} from './components/interviewTime.js';\nconst original='2026-11-01T05:30:45+00:00';if(localInterviewInput(original)!=='2026-11-01T01:30'||interviewEditInstant('2026-11-01T01:30',original)!==original)process.exit(1);for(const value of ['2026-03-08T02:30','2026-11-01T01:30']){let failed=false;try{utcInterviewInstant(value)}catch{failed=true}if(!failed)process.exit(2)}if(utcInterviewInstant('2026-11-01T03:30')!=='2026-11-01T08:30:00.000Z')process.exit(3);`;
 const result=spawnSync(process.execPath,["--input-type=module","-e",script],{cwd:new URL("..",import.meta.url),env:{...process.env,TZ:"America/New_York"},encoding:"utf8"});
 assert.equal(result.status,0,result.stderr);
 const utc=spawnSync(process.execPath,["--input-type=module","-e",`import {localInterviewInput,utcInterviewInstant} from './components/interviewTime.js';if(localInterviewInput('0001-01-01T00:00:00Z')!=='0001-01-01T00:00'||utcInterviewInstant('0001-01-01T00:00')!=='0001-01-01T00:00:00.000Z')process.exit(1);`],{cwd:new URL("..",import.meta.url),env:{...process.env,TZ:"UTC"},encoding:"utf8"});
 assert.equal(utc.status,0,utc.stderr);
});
