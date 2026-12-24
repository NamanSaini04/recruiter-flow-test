import test from 'node:test';
import assert from 'node:assert/strict';
import { getScorePreview } from '../components/scorePreview.js';
const C='10000000-0000-4000-8000-000000000001', J='10000000-0000-4000-8000-000000000002', A='10000000-0000-4000-8000-000000000003', H='10000000-0000-4000-8000-000000000004';
const selections=[{kind:'apply',id:A},{kind:'hunt',id:H}], stages=['cv','questionnaire','psychometric','interview'];
const payload=()=>({client_id:C,job_id:J,configured:true,settings:{incarnation_id:'10000000-0000-4000-8000-000000000099',revision:1,weights:{cv:'30',questionnaire:'10',psychometric:'25',interview:'35'}},candidates:selections.map(c=>({...c,overall_score:null,stages:stages.map(stage=>({stage,availability:'unavailable',score:null}))}))});
test('scope, exact weight sum and unavailable values are enforced', async () => {
  const old=global.fetch;
  try {
    let data=payload(); global.fetch=async()=>new Response(JSON.stringify(data),{status:200,headers:{'content-type':'application/json'}});
    assert.equal((await getScorePreview(C,J,'fictional',selections)).settings.revision,1);
    for (const change of [x=>x.settings.weights.cv='30.0000000000000000001', x=>x.candidates[0].stages[0].score=0, x=>x.candidates[0].overall_score=0, x=>x.candidates.reverse(), x=>x.settings={revision:2,weights:null}, x=>x.candidates[0].rank=1]) {
      data=payload(); change(data); await assert.rejects(getScorePreview(C,J,'fictional',selections));
    }
  } finally {global.fetch=old;}
});
test('client rejects duplicate and malformed input before request',async()=>{
  const old=global.fetch; let called=false; global.fetch=()=>{called=true;};
  try {await assert.rejects(getScorePreview(C,J,'fictional',[selections[0],selections[0]])); assert.equal(called,false);} finally {global.fetch=old;}
});
