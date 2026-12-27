import test from "node:test";
import assert from "node:assert/strict";
import { comparisonTotals } from "../components/comparisonTotals.js";

const candidate = () => ({
  framework: {competencies: [{name:"A",weight:50}, {name:"B",weight:30}, {name:"C",weight:20}]},
  assessment: {coverage:100, overall_score:61, assessment_result:{competencies:[
    {competency_name:"A",score:80}, {competency_name:"B",score:70}, {competency_name:"C",score:0},
  ]}},
  overrides:[{competency_name:"B",score:40}], adjusted_coverage:100, adjusted_overall_score:52,
});

test("competency mean and saved weighted totals stay separate from manual overrides", () => {
  const item = candidate(), before = structuredClone(item);
  assert.deepEqual(comparisonTotals(item), {original:50, effective:40, weightedOriginal:61, weightedEffective:52});
  assert.deepEqual(item, before);
  item.overrides[0].score = 0;
  item.adjusted_overall_score = 40;
  assert.deepEqual(comparisonTotals(item), {original:50, effective:26.67, weightedOriginal:61, weightedEffective:40});
});

test("missing, invalid and unassessed scores never become invented totals", () => {
  const item = candidate();
  item.assessment.assessment_result.competencies[2].score = null;
  item.assessment.coverage = 80; item.assessment.overall_score = null;
  item.overrides.push({competency_name:"C",score:0});
  assert.deepEqual(comparisonTotals(item), {original:null, effective:40, weightedOriginal:null, weightedEffective:52});
  item.overrides[0].score = 101;
  assert.deepEqual(comparisonTotals(item), {original:null, effective:null, weightedOriginal:null, weightedEffective:null});
  assert.equal(comparisonTotals({assessment:null}), null);
  assert.equal(comparisonTotals({...candidate(),framework:{competencies:[]}}), null);
});

test("five competencies retain separate unweighted and weighted original and effective values", () => {
  const names = ["A", "B", "C", "D", "E"];
  const item = {framework:{competencies:names.map((name, index) => ({name, weight:[10,15,20,25,30][index]}))},
    assessment:{coverage:100, overall_score:65, assessment_result:{competencies:names.map((name, index) => ({competency_name:name, score:[90,80,70,60,50][index]}))}},
    overrides:[{competency_name:"E",score:100}], adjusted_coverage:100, adjusted_overall_score:80};
  assert.deepEqual(comparisonTotals(item), {original:70, effective:80, weightedOriginal:65, weightedEffective:80});
});
