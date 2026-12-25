"""Local-only fictional evidence, no model or provider calls."""
import json
from copy import deepcopy

import pytest

from backend.candidate_input_minimizer import build_local_evidence_inventory
from backend.candidate_privacy_guard import CandidatePrivacyUnavailable, require_verified_candidate_inputs

SENSITIVE = 'Fictional Alex Example, alex@example.test, age 42, nationality and marital status.'
RECORDS = [
    {'source':'cv', 'competency_slot':1, 'source_text':SENSITIVE+' Built a fictional database.', 'quote':'Built a fictional database.'},
    {'source':'screening', 'competency_slot':1, 'question_id':1, 'source_text':'Fictional Alex built a report.', 'quote':'built a report'},
    {'source':'recruiter_attested', 'competency_slot':2, 'source_text':'Fictional project delivered.', 'quote':'project delivered', 'recruiter_attested':True},
]


def test_inventory_excludes_all_free_text_and_retains_local_source_bound_citations():
    original = deepcopy(RECORDS)
    inventory, citations = build_local_evidence_inventory(RECORDS)
    output = json.dumps(inventory.model_dump(mode='json'))
    assert inventory.purpose == 'local_inventory_not_model_input'
    for phrase in (SENSITIVE, 'Fictional Alex', 'database', 'report', 'project delivered', 'example.test'):
        assert phrase not in output
    assert citations['E001'] == {'source':'cv','question_id':None,'quote':'Built a fictional database.'}
    assert citations['E002']['question_id'] == 1
    assert citations['E003']['source'] == 'recruiter_attested'
    assert RECORDS == original
    with pytest.raises(CandidatePrivacyUnavailable):
        require_verified_candidate_inputs()


@pytest.mark.parametrize('patch', [
    {'name': SENSITIVE}, {'source': 'search_snippet'}, {'source': 'recruiter_submitted_unverified'},
    {'competency_slot': True}, {'competency_slot': 0}, {'quote': 'invented fictional evidence'},
    {'question_id': 1}, {'recruiter_attested': True}, {'quote': '   '},
])
def test_unapproved_fields_invalid_provenance_and_bad_source_fail_closed(patch):
    with pytest.raises(ValueError) as exc:
        build_local_evidence_inventory([{**RECORDS[0], **patch}])
    assert SENSITIVE not in str(exc.value)


def test_hunt_requires_explicit_recruiter_attestation_and_screening_requires_question():
    unverified = {**RECORDS[2], 'recruiter_attested': False}
    no_question = {k:v for k,v in RECORDS[1].items() if k != 'question_id'}
    for item in (unverified, no_question):
        with pytest.raises(ValueError): build_local_evidence_inventory([item])


def test_even_a_sensitive_exact_excerpt_is_not_in_the_inventory():
    inventory, citations = build_local_evidence_inventory([{**RECORDS[0], 'quote': SENSITIVE}])
    assert SENSITIVE not in inventory.model_dump_json()
    # Local citations remain sensitive and must not be sent to a provider.
    assert citations['E001']['quote'] == SENSITIVE


def test_duplicate_and_oversize_inputs_are_rejected():
    with pytest.raises(ValueError): build_local_evidence_inventory([RECORDS[0], RECORDS[0]])
    with pytest.raises(ValueError): build_local_evidence_inventory([])
    with pytest.raises(ValueError): build_local_evidence_inventory([RECORDS[0]] * 101)
