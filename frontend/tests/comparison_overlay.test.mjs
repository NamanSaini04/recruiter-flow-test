import test from "node:test";
import assert from "node:assert/strict";
import { comparisonOverlay } from "../components/overlayModel.js";
import { radarPoints } from "../components/radarModel.js";

const candidate = () => ({
  framework: { competencies: [
    {name:"Planning",description:"Plans work",weight:40},
    {name:"Delivery",description:"Delivers work",weight:35},
    {name:"Design",description:"Designs systems",weight:25},
  ] },
  assessment: { assessment_result: { competencies: [
    {competency_name:"Planning",score:80}, {competency_name:"Delivery",score:0}, {competency_name:"Design",score:55},
  ] } },
  overrides: [{competency_name:"Planning",score:0}],
});

test("up to four candidates retain captured axes and separate original/effective scores", () => {
  const allFour = comparisonOverlay(Array.from({length:4}, candidate), "original");
  assert.equal(allFour.series.filter(series => series.complete).length, 4);
  assert.deepEqual(allFour.series.map(series => series.index), [0, 1, 2, 3]);
  const values = [candidate(), candidate(), candidate(), candidate()];
  values[1].framework.competencies.reverse();
  values[2].assessment.assessment_result.competencies[2].score = null;
  values[2].overrides.push({competency_name:"Design",score:0});
  values[3].assessment = null;
  const before = structuredClone(values);
  const original = comparisonOverlay(values, "original");
  assert.deepEqual(original.series.map(s => s.index), [0, 1, 2]);
  assert.deepEqual(original.missingAssessments, [3]);
  assert.deepEqual(original.series[1].scores, [80, 0, 55]);
  assert.deepEqual(original.series.map(s => s.complete), [true, true, false]);
  assert.equal(radarPoints(original.series[2].scores), null);
  const effective = comparisonOverlay(values, "effective");
  assert.deepEqual(effective.series[2].scores, [0, 0, 0]);
  assert.equal(effective.series[2].complete, true);
  assert.equal(effective.series[2].rows[2].overridden, true);
  assert.deepEqual(values, before);
});

test("no overlay for differing definitions, weights, missing frameworks or fewer than three axes", () => {
  for (const change of [
    c => {c.framework.competencies[0].description = "Another definition";},
    c => {c.framework.competencies[0].weight = 41;},
    c => {c.framework.competencies[0].name = "Other name";},
    c => {delete c.framework.competencies[0].description;},
    c => {c.framework.competencies.pop();},
  ]) {
    const first = candidate(), second = candidate(); change(second);
    assert.equal(comparisonOverlay([first, second], "original").reason, "framework");
  }
  assert.equal(comparisonOverlay([candidate(), {assessment:null}], "original").reason, "assessments");
  assert.equal(comparisonOverlay([candidate()], "original").reason, "selection");
  assert.equal(comparisonOverlay(Array.from({length:5}, candidate), "original").reason, "selection");
  assert.equal(comparisonOverlay([candidate(), candidate()], "invented").reason, "selection");
});
