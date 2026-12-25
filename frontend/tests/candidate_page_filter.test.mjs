import assert from 'node:assert/strict';
import { test } from 'node:test';
import { matchesCandidatePage } from '../components/candidatePageFilter.js';

const applicant = {candidate_name:'Fictional Example', candidate_email:'fictional@example.test', status:'Under Review'};
const hunt = {source_title:'Fictional Engineer', source_url:'https://www.linkedin.com/in/private/', status:'Hunted'};

test('applicant matching is case-insensitive and scoped to name or email and stage', () => {
  assert.equal(matchesCandidatePage(applicant, 'apply', ' EXAMPLE ', ''), true);
  assert.equal(matchesCandidatePage(applicant, 'apply', 'FICTIONAL@', 'Under Review'), true);
  assert.equal(matchesCandidatePage(applicant, 'apply', 'fictional', 'Interview'), false);
  assert.equal(matchesCandidatePage(applicant, 'apply', 'missing', ''), false);
  assert.equal(matchesCandidatePage(applicant, 'apply', '', ''), true);
});

test('HUNT matching uses title and stage, not an unverified URL', () => {
  assert.equal(matchesCandidatePage(hunt, 'hunt', 'ENGINEER', 'Hunted'), true);
  assert.equal(matchesCandidatePage(hunt, 'hunt', 'private', ''), false);
  assert.equal(matchesCandidatePage(hunt, 'hunt', '', 'Rejected'), false);
});

test('malformed data or unknown kinds fail closed', () => {
  for (const [item, kind, query, stage] of [[null,'apply','',''], [{},'hunt','',''], [hunt,'unknown','',''], [hunt,'hunt',null,''], [hunt,'hunt','',null]])
    assert.equal(matchesCandidatePage(item, kind, query, stage), false);
});
