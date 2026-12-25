import assert from 'node:assert/strict';
import { test } from 'node:test';
import { validMobile, validContactText, normalizeLinkedIn, validCandidateContact } from '../components/candidateContact.js';

test('candidate mobile and contact details are bounded and validated', () => {
  assert.equal(validMobile('+971 50 123 4567'), true);
  for (const value of ['1234', 'abc12345', '１２３４５', '1'.repeat(33), ' 12345']) assert.equal(validMobile(value), false);
  assert.equal(validContactText('Fictional City'), true);
  assert.equal(validContactText('例'.repeat(160)), true);
  for (const value of ['', ' padded ', 'x\u202ey', 'x\ny', 'x'.repeat(161)]) assert.equal(validContactText(value), false);
});

test('only canonical public LinkedIn profile links can be sent or rendered', () => {
  assert.equal(normalizeLinkedIn('HTTPS://LinkedIn.com/in/Fictional-Engineer?tracking=fictional#top'), 'https://www.linkedin.com/in/fictional-engineer/');
  for (const value of ['http://linkedin.com/in/name', 'https://linkedin.com.evil.test/in/name', 'https://user@linkedin.com/in/name', 'https://linkedin.com:443/in/name', 'https://linkedin.com/company/name', 'https://linkedin.com/in/../name', 'https://linkedin.com/in/name\n']) assert.equal(normalizeLinkedIn(value), null);
  const candidate = {mobile_number: null, current_location: null, linkedin_url: 'https://www.linkedin.com/in/fictional-engineer/', work_status: null};
  assert.equal(validCandidateContact(candidate), true);
  assert.equal(validCandidateContact({}), true); // legacy record
  assert.equal(validCandidateContact({...candidate, linkedin_url: 'javascript:alert(1)'}), false);
  assert.equal(validCandidateContact({...candidate, linkedin_url: 'https://linkedin.com/in/name'}), false);
  assert.equal(validCandidateContact({mobile_number: null}), false);
  assert.equal(validCandidateContact(null), false);
});
