import test from "node:test";
import assert from "node:assert/strict";
import { comparisonRadar, radarPoints } from "../components/radarModel.js";

const candidate = () => ({
  framework: { competencies: [{name:"Planning",weight:40}, {name:"Delivery",weight:35}, {name:"Design",weight:25}] },
  assessment: { assessment_result: { competencies: [
    {competency_name:"Delivery",score:0}, {competency_name:"Design",score:null}, {competency_name:"Planning",score:80},
  ] } },
  overrides: [{competency_name:"Planning",score:75}, {competency_name:"Design",score:0}],
});

test("individual captured frameworks retain original, override, zero, missing and weight without mutation", () => {
  const data = candidate(), before = structuredClone(data), model = comparisonRadar(data);
  assert.deepEqual(model.rows, [
    {name:"Planning",weight:40,original:80,adjusted:75,overridden:true},
    {name:"Delivery",weight:35,original:0,adjusted:0,overridden:false},
    {name:"Design",weight:25,original:null,adjusted:0,overridden:true},
  ]);
  assert.equal(model.originalComplete, false);
  assert.equal(model.adjustedComplete, true);
  assert.deepEqual(data, before);
  const other = candidate(); other.framework.competencies[0].weight = 20;
  assert.equal(comparisonRadar(other).rows[0].weight, 20);
  assert.equal(model.rows[0].weight, 40);
  assert.equal(comparisonRadar({assessment:null}), null);
});

test("radar polygons require at least three complete, valid scores", () => {
  assert.equal(radarPoints([80, null, 50]), null);
  assert.equal(radarPoints([80, 50]), null);
  assert.equal(radarPoints([80, 101, 50]), null);
  assert.equal(radarPoints([0, 0, 0]), "120.00,120.00 120.00,120.00 120.00,120.00");
  assert.equal(radarPoints([100, 100, 100]).split(" ").length, 3);
});
