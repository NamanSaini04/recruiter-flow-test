import { test } from "node:test";
import assert from "node:assert/strict";
import { displaySalary, validCandidateTerms, validSalaryText } from "../components/candidateTerms.js";

const blank = {current_salary:null,expected_salary:null,salary_currency:null,salary_period:null,notice_period_days:null};

test("legacy and explicitly absent terms stay unavailable", () => {
  assert.equal(validCandidateTerms({}), true);
  assert.equal(validCandidateTerms(blank), true);
  assert.equal(displaySalary(undefined, undefined, undefined), "Not provided");
  assert.equal(validCandidateTerms({current_salary:null}), false);
});

test("precise salary strings and zero notice remain distinct from missing values", () => {
  const saved = {...blank,current_salary:"0.00",expected_salary:"9999999999.99",salary_currency:"AED",salary_period:"monthly",notice_period_days:0};
  assert.equal(validCandidateTerms(saved), true);
  assert.equal(displaySalary(saved.current_salary,saved.salary_currency,saved.salary_period), "AED 0.00 (monthly)");
  for (const value of ["100.123", "-1", "10000000000", "1e3", 1, ""]) assert.equal(validSalaryText(value), false);
  for (const invalid of [{...saved,expected_salary:2},{...saved,salary_currency:"aed"},{...saved,salary_period:"weekly"},
    {...saved,notice_period_days:3651},{...blank,salary_currency:"AED",salary_period:"annual"}]) {
    assert.equal(validCandidateTerms(invalid), false);
  }
});
