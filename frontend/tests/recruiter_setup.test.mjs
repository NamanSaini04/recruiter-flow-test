import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { getRecruiterSetup, saveRecruiterSetup, setupMatches, validRecruiterSetupInput } from "../components/recruiterSetupApi.js";

const owner="10000000-0000-4000-8000-000000000001", workspace="10000000-0000-4000-8000-000000000002", client="10000000-0000-4000-8000-000000000003";
const setup={id:workspace,owner_id:owner,display_name:"Fictional recruiter",workspace_name:null,selected_client_id:null,selected_client_unavailable:false,revision:1};
const json = (value, status=200) => new Response(JSON.stringify(value), {status,headers:{"Content-Type":"application/json"}});
afterEach(() => mock.restoreAll());

test("setup read is scoped to authenticated session and accepts an absent setup", async () => {
  const fetch=mock.method(globalThis,"fetch",async()=>json({setup:null}));
  assert.equal(await getRecruiterSetup("fictional-token"), null);
  assert.ok(fetch.mock.calls[0].arguments[0].endsWith("/recruiter/setup"));
  assert.equal(fetch.mock.calls[0].arguments[1].headers.Authorization,"Bearer fictional-token");
  await assert.rejects(getRecruiterSetup(""));
  fetch.mock.mockImplementation(async()=>json({setup:{...setup, selected_client_unavailable:true, selected_client_id:client}}));
  await assert.rejects(getRecruiterSetup("fictional-token"),/Invalid workspace setup/);
  fetch.mock.mockImplementation(async()=>json({setup:{...setup, extra:"unexpected"}}));
  await assert.rejects(getRecruiterSetup("fictional-token"),/Invalid workspace setup/);
});

test("profile-only setup is explicit, idempotently retriable and contains no owner input", async () => {
  const fetch=mock.method(globalThis,"fetch",async()=>json({setup}));
  const desired={display_name:"Fictional recruiter",workspace_name:null,selected_client_id:null,expected_revision:0};
  assert.deepEqual(await saveRecruiterSetup("fictional-token",desired,null),setup);
  const options=fetch.mock.calls[0].arguments[1];
  assert.equal(options.method,"PUT"); assert.deepEqual(JSON.parse(options.body),desired);
  assert.equal(Object.hasOwn(JSON.parse(options.body),"owner_id"),false);
  await saveRecruiterSetup("fictional-token",desired,null);
  assert.deepEqual(fetch.mock.calls[1].arguments[1].body,options.body);
  fetch.mock.mockImplementation(async()=>json({setup:{...setup,owner_id:client,revision:2}}));
  await assert.rejects(saveRecruiterSetup("fictional-token",{...desired,expected_revision:1},setup),/could not be confirmed/);
});

test("setup input and reconciliation preserve identity, null selection and control safety", () => {
  assert.equal(validRecruiterSetupInput("Fictional recruiter",null,null),true);
  assert.equal(validRecruiterSetupInput("Fictional\u202erecruiter",null,null),false);
  assert.equal(validRecruiterSetupInput("Fictional recruiter"," ",null),false);
  const desired={display_name:setup.display_name,workspace_name:null,selected_client_id:null,expected_revision:1};
  assert.equal(setupMatches(setup,desired,setup),true);
  assert.equal(setupMatches({...setup,selected_client_unavailable:true},desired,setup),false);
  assert.equal(setupMatches({...setup,owner_id:client},desired,setup),false);
});
