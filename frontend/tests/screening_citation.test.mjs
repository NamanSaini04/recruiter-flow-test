import assert from "node:assert/strict";
import { test } from "node:test";
import { capturedScreeningQuestion } from "../components/screeningCitation.js";

test("screening citations use only the matching captured question and competency", () => {
  const questions = [{competency_name:"Python",question:"Describe a fictional project."}];
  const citation = {source:"screening",question_id:1};
  assert.equal(capturedScreeningQuestion(questions, citation, "Python"), "Describe a fictional project.");
  for (const [q, e, skill] of [[null,citation,"Python"],[questions,citation,"SQL"],
    [questions,{...citation,question_id:2},"Python"],[questions,{...citation,question_id:0},"Python"],
    [questions,{source:"cv",question_id:1},"Python"]]) assert.equal(capturedScreeningQuestion(q,e,skill),null);
});
