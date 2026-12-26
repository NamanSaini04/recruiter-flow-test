import test from "node:test";
import assert from "node:assert/strict";
import { withOverrideProvenance } from "../components/overrideProvenance.js";

const assessment = {assessment_id:"10000000-0000-4000-8000-000000000001"};
const override = {competency_name:"Fictional skill", score:0, event_id:12};
const event = {id:12, action:"score_override", assessment_id:assessment.assessment_id, competency_name:override.competency_name, updated_value:0, reason:"Fictional review", actor_id:"10000000-0000-4000-8000-000000000002"};

test("binds only the exact saved override event and preserves a zero score", () => {
  assert.equal(withOverrideProvenance([override],[event],assessment,"apply")[0].event.reason,"Fictional review");
  assert.equal(withOverrideProvenance([override],[],assessment,"apply")[0].event,null);
  assert.equal(withOverrideProvenance([override],[{...event,action:undefined}],assessment,"hunt")[0].score,0);
  for (const bad of [{...event,assessment_id:"10000000-0000-4000-8000-000000000003"},{...event,competency_name:"Other"},{...event,updated_value:1},{...event,action:"stage",assessment_id:null}]) {
    assert.throws(()=>withOverrideProvenance([override],[bad],assessment,"apply"),error=>error.status===409);
  }
  assert.throws(()=>withOverrideProvenance([override],[event,event],assessment,"apply"),error=>error.status===409);
});
