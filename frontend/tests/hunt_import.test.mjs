import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { request } from "../components/api.js";
import { huntImportCanCommit, huntImportUiAllowed, previewHuntImport, commitHuntImport, getHuntImportHistory, getHuntImportBatchItems, startHuntRecovery, listHuntRecovery, processHuntRecovery } from "../components/huntImportApi.js";

const client = "10000000-0000-4000-8000-000000000001", job = "10000000-0000-4000-8000-000000000002";
const requestId = "10000000-0000-4000-8000-000000000003", actor = "10000000-0000-4000-8000-000000000004";
const rows = Array.from({length:50}, (_, i) => ({source_url:`https://www.linkedin.com/in/fictional-${i}/`, source_title:`Fictional ${i}`}));
const json = (data, status = 200) => new Response(JSON.stringify(data), {status, headers:{"Content-Type":"application/json"}});
afterEach(() => mock.restoreAll());

test("recoverable imports enforce scope, item state and attempt identity", async () => {
  const item={...rows[0],ordinal:1,status:"pending",candidate_id:null,attempt:0,error_code:null};
  const batch={request_id:requestId,created_at:"2026-12-25T00:00:00Z",items:[item]};
  const fetch=mock.method(globalThis,"fetch",async()=>json(batch));
  assert.equal((await startHuntRecovery(client,job,"token",requestId,[rows[0]])).items[0].status,"pending");
  fetch.mock.mockImplementation(async()=>json({batches:[batch],has_more:false}));
  assert.equal((await listHuntRecovery(client,job,"token")).batches.length,1);
  fetch.mock.mockImplementation(async()=>json({...batch,items:[{...item,status:"successful",candidate_id:actor,attempt:1}]}));
  assert.equal((await processHuntRecovery(client,job,"token",requestId,item,actor)).items[0].status,"successful");
  fetch.mock.mockImplementation(async()=>json({...batch,items:[{...item,status:"successful",candidate_id:null,attempt:1}]}));
  await assert.rejects(processHuntRecovery(client,job,"token",requestId,item,actor));
});

test("candidate outcomes are scoped and reject malformed or duplicate records", async () => {
  const item = {candidate_id:actor, created:true};
  const fetch = mock.method(globalThis,"fetch",async()=>json({available:true,items:[item]}));
  assert.deepEqual(await getHuntImportBatchItems(client,job,"token",requestId),{available:true,items:[item]});
  assert.ok(fetch.mock.calls[0].arguments[0].endsWith(`/history/${requestId}/items`));
  fetch.mock.mockImplementation(async()=>json({available:true,items:[item,item]}));
  await assert.rejects(getHuntImportBatchItems(client,job,"token",requestId));
  fetch.mock.mockImplementation(async()=>json({available:false,items:[]}));
  assert.equal((await getHuntImportBatchItems(client,job,"token",requestId)).available,false);
});

test("the optional UI gate permits only explicit local configuration", () => {
  const location = {href:"http://127.0.0.1:3000/workspace"};
  assert.equal(huntImportUiAllowed(location, true, "http://127.0.0.1:8001", false), true);
  assert.equal(huntImportUiAllowed(location, false, "http://127.0.0.1:8001", false), false);
  assert.equal(huntImportUiAllowed(location, true, "https://api.example.test", false), false);
  assert.equal(huntImportUiAllowed({href:"https://example.test/workspace"}, true, "http://127.0.0.1:8001", false), false);
  assert.equal(huntImportUiAllowed(location, true, "http://127.0.0.1:8001", true), false);
});

test("preview sends only an explicitly supplied bounded file to the scoped route", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({items:rows}));
  const file = new Blob(["fictional"], {type:"text/csv"});
  assert.equal((await previewHuntImport(client, job, "fictional-token", file, "csv")).length, 50);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.ok(url.endsWith(`/clients/${client}/jobs/${job}/hunt/import/preview?kind=csv`));
  assert.equal(options.headers.Authorization, "Bearer fictional-token");
  assert.equal(options.headers["Content-Type"], "application/octet-stream");
  assert.equal(options.body, file); assert.equal(options.cache, "no-store");
  await assert.rejects(previewHuntImport(client, job, "", file, "csv"));
  await assert.rejects(previewHuntImport(client, job, "token", new Blob([new Uint8Array(256 * 1024 + 1)]), "xlsx"));
  await assert.rejects(request("/test", {body:{}, rawFile:file}));
  fetch.mock.mockImplementation(async () => json({items:[rows[0], rows[0]]}));
  await assert.rejects(previewHuntImport(client, job, "token", file, "csv"), /Invalid import preview/);
  fetch.mock.mockImplementation(async () => json({items:[{...rows[0], source_url:"https://unsafe.example.test/"}]}));
  await assert.rejects(previewHuntImport(client, job, "token", file, "csv"), /Invalid import preview/);
  fetch.mock.mockImplementation(async () => json({items:[{...rows[0], source_url:[rows[0].source_url]}]}));
  await assert.rejects(previewHuntImport(client, job, "token", file, "csv"), /Invalid import preview/);
});

test("commit retains the exact request ID and rejects malformed receipts", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => json({request_id:requestId, created:48, duplicates:2}));
  assert.equal((await commitHuntImport(client, job, "token", requestId, rows)).created, 48);
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), {request_id:requestId, items:rows});
  await commitHuntImport(client, job, "token", requestId, rows);
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body), JSON.parse(fetch.mock.calls[0].arguments[1].body));
  fetch.mock.mockImplementation(async () => json({request_id:requestId, created:49, duplicates:2}));
  await assert.rejects(commitHuntImport(client, job, "token", requestId, rows), /could not be confirmed/);
  await assert.rejects(commitHuntImport(client, job, "token", requestId, [...rows, rows[0]]));
});

test("fifty bounded long Unicode titles fit within the import request limit", () => {
  const longRows = rows.map((row, i) => ({source_url:`https://www.linkedin.com/in/${String(i).padStart(3, "0")}${"a".repeat(97)}/`, source_title:"界".repeat(200)}));
  assert.equal(huntImportCanCommit(longRows), true);
  assert.equal(huntImportCanCommit(longRows.map(row => ({...row, source_title:"🛠".repeat(200)}))), true);
  assert.equal(huntImportCanCommit([...longRows, longRows[0]]), false);
});

test("history is scoped and validates metadata without accepting candidate contents", async () => {
  const event = {request_id:requestId, actor_id:actor, created_count:48, duplicate_count:2, created_at:"2026-12-25T00:00:00Z"};
  const fetch = mock.method(globalThis, "fetch", async () => json({events:[event]}));
  assert.deepEqual(await getHuntImportHistory(client, job, "token"), [event]);
  assert.ok(fetch.mock.calls[0].arguments[0].endsWith(`/clients/${client}/jobs/${job}/hunt/import/history`));
  fetch.mock.mockImplementation(async () => json({events:[{...event, source_title:"unexpected"}]}));
  await assert.rejects(getHuntImportHistory(client, job, "token"), /Invalid import history/);
});
