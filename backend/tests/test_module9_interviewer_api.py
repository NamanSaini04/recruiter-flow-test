"""Fictional API contract tests: no external Auth or PostgREST traffic."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from module9_interviewer import make_interviewer_router

OWNER, INTERVIEWER, OTHER, CLIENT, JOB, INTERVIEW, GRANT, ASSIGNMENT, REQUEST, CANDIDATE, Q1, Q2 = [str(uuid4()) for _ in range(12)]
STAMP = datetime.now(timezone.utc).isoformat()
BASE = f'/module9/interviewer/clients/{CLIENT}/jobs/{JOB}/interviews/{INTERVIEW}'
A_PATH = f'/module9/interviewer/assignments/{ASSIGNMENT}'
ASSIGNMENT_RECORD = {
    'id': ASSIGNMENT, 'client_id': CLIENT, 'job_id': JOB, 'interview_id': INTERVIEW, 'grant_id': GRANT,
    'interviewer_id': INTERVIEWER, 'candidate_kind': 'apply', 'state': 'active', 'revision': 1,
    'created_by': OWNER, 'created_at': STAMP, 'revoked_by': None, 'revoked_at': None,
}
EVAL = {'competency_name': 'Python', 'rating': 4, 'evidence': 'Fictional project evidence', 'note': ''}
SCORE = {'assignment_id': ASSIGNMENT, 'interview_id': INTERVIEW, 'client_id': CLIENT, 'job_id': JOB,
         'candidate_kind': 'apply', 'interviewer_id': INTERVIEWER, 'revision': 1, 'request_id': REQUEST,
         'actor_id': INTERVIEWER, 'created_at': STAMP, 'evaluations': [EVAL]}
GUIDE = {'id': INTERVIEW, 'candidate_kind': 'apply', 'candidate_id': CANDIDATE, 'status': 'scheduled',
         'scheduled_at': STAMP, 'duration_minutes': 60,
         'questions': [{'id': Q1, 'competency_name': 'Python', 'question': 'Describe a fictional project.'},
                       {'id': Q2, 'competency_name': 'Delivery', 'question': 'Describe a fictional delivery.'}],
         'framework_revision': 1,
         'framework': {'competencies': [{'name': 'Python', 'description': 'Fictional coding', 'weight': 60},
                                        {'name': 'Delivery', 'description': 'Fictional delivery', 'weight': 40}]},
         'framework_approved_at': STAMP, 'framework_approved_by': OWNER}
BODY = {'id': ASSIGNMENT, 'request_id': REQUEST, 'grant_id': GRANT, 'candidate_kind': 'apply'}
SUBMIT = {'request_id': REQUEST, 'expected_revision': 0, 'candidate_kind': 'apply', 'evaluations': [EVAL]}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.setenv('INTERVIEW_DEV_ENABLED', 'true')
    monkeypatch.setenv('MODULE9_INTERVIEWER_DEV_ENABLED', 'true')
    monkeypatch.delenv('HUNT_ENABLED', raising=False)
    identity = Mock(return_value=(OWNER, 'fictional-recruiter-token'))
    isolated = Mock()
    rpc = Mock()
    app = FastAPI()
    def authenticated_identity():
        return identity()
    app.include_router(make_interviewer_router(authenticated_identity, isolated, rpc))
    return TestClient(app), identity, isolated, rpc


def test_default_off_and_isolation_gate_before_auth(api, monkeypatch):
    client, identity, isolated, rpc = api
    for name in ('MODULE9_ACCESS_DEV_ENABLED', 'INTERVIEW_DEV_ENABLED', 'MODULE9_INTERVIEWER_DEV_ENABLED'):
        monkeypatch.setenv(name, 'false')
        assert client.get('/module9/interviewer/assignments?candidate_kind=apply').status_code == 503
        monkeypatch.setenv(name, 'true')
    identity.assert_not_called(); rpc.assert_not_called()
    isolated.side_effect = HTTPException(503, 'Unavailable.')
    assert client.get('/module9/interviewer/assignments?candidate_kind=apply').status_code == 503
    identity.assert_not_called(); rpc.assert_not_called()


def test_assign_forwards_verified_user_and_exact_scope_and_accepts_current_replay(api):
    client, identity, _, rpc = api
    rpc.return_value = deepcopy(ASSIGNMENT_RECORD)
    response = client.post(BASE + '/assignments', json=BODY)
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert rpc.call_args.args == ('m9_interview_assign', (OWNER, 'fictional-recruiter-token'), {
        'p_id': ASSIGNMENT, 'p_request_id': REQUEST, 'p_client_id': CLIENT, 'p_job_id': JOB,
        'p_interview_id': INTERVIEW, 'p_grant_id': GRANT, 'p_candidate_kind': 'apply'})
    assert response.json()['interviewer_id'] == INTERVIEWER
    # A same-ID replay returns the current record, which may already be revoked.
    rpc.return_value = {**ASSIGNMENT_RECORD, 'state': 'revoked', 'revision': 2, 'revoked_by': OWNER, 'revoked_at': STAMP}
    assert client.post(BASE + '/assignments', json=BODY).json()['state'] == 'revoked'
    assert identity.call_count == 2


@pytest.mark.parametrize('change', [{'client_id': OTHER}, {'job_id': OTHER}, {'interview_id': OTHER},
                                     {'grant_id': OTHER}, {'created_by': OTHER}, {'candidate_kind': 'hunt'},
                                     {'state': 'active', 'revoked_by': OWNER}])
def test_assign_rejects_tampered_receipts(api, change):
    client, _, _, rpc = api
    rpc.return_value = {**ASSIGNMENT_RECORD, **change}
    assert client.post(BASE + '/assignments', json=BODY).status_code == 502


def test_kind_gate_is_checked_before_mutations_and_revoke_remains_available(api):
    client, _, _, rpc = api
    assert client.post(BASE + '/assignments', json={**BODY, 'candidate_kind': 'hunt'}).status_code == 503
    assert client.get(A_PATH + '?candidate_kind=hunt').status_code == 503
    assert client.post(A_PATH + '/scorecards', json={**SUBMIT, 'candidate_kind': 'hunt'}).status_code == 503
    assert client.get(A_PATH + '/history?candidate_kind=hunt').status_code == 503
    assert client.get(BASE + '/scorecards?candidate_kind=hunt').status_code == 503
    rpc.assert_not_called()
    rpc.return_value = {**ASSIGNMENT_RECORD, 'candidate_kind': 'hunt', 'state': 'revoked', 'revision': 2,
                        'revoked_by': OWNER, 'revoked_at': STAMP}
    result = client.post(A_PATH + '/revoke', json={'client_id': CLIENT, 'job_id': JOB, 'request_id': REQUEST, 'expected_revision': 1})
    assert result.status_code == 200 and result.json()['state'] == 'revoked'


def test_hunt_owner_metadata_recovery_remains_available_without_content(api, monkeypatch):
    client, _, _, rpc = api
    monkeypatch.delenv('INTERVIEW_DEV_ENABLED', raising=False)
    metadata = {**ASSIGNMENT_RECORD, 'candidate_kind': 'hunt'}
    rpc.return_value = {'items': [metadata], 'has_more': False}
    result = client.get(BASE + '/assignments?candidate_kind=hunt')
    assert result.status_code == 200 and result.json()['items'][0]['id'] == ASSIGNMENT
    assert set(result.json()['items'][0]) == set(metadata)
    event = {'id': 1, 'assignment_id': ASSIGNMENT, 'client_id': CLIENT, 'job_id': JOB, 'interview_id': INTERVIEW,
             'interviewer_id': INTERVIEWER, 'action': 'assigned', 'actor_id': OWNER, 'revision': 1, 'created_at': STAMP}
    rpc.return_value = {'events': [event], 'has_more': False}
    assert client.get(BASE + '/assignments/history?candidate_kind=hunt').status_code == 200
    # A foreign owner cannot use metadata recovery as a side channel.
    rpc.side_effect = HTTPException(404, 'Unavailable.')
    assert client.get(BASE + '/assignments?candidate_kind=hunt').status_code == 404
    assert client.get(BASE + '/assignments/history?candidate_kind=hunt').status_code == 404
    assert client.get(BASE + '/scorecards?candidate_kind=hunt').status_code == 503
    rpc.side_effect = None
    rpc.return_value = {**metadata, 'state': 'revoked', 'revision': 2, 'revoked_by': OWNER, 'revoked_at': STAMP}
    revoked = client.post(A_PATH + '/revoke', json={'client_id': CLIENT, 'job_id': JOB, 'request_id': REQUEST, 'expected_revision': 1})
    assert revoked.status_code == 200 and set(revoked.json()) == set(metadata)


def test_hunt_opt_in_is_still_scoped_and_passed_explicitly(api, monkeypatch):
    client, _, _, rpc = api
    monkeypatch.setenv('HUNT_ENABLED', 'true')
    rpc.return_value = {**ASSIGNMENT_RECORD, 'candidate_kind': 'hunt'}
    result = client.post(BASE + '/assignments', json={**BODY, 'candidate_kind': 'hunt'})
    assert result.status_code == 200
    assert rpc.call_args.args[2]['p_candidate_kind'] == 'hunt'
    rpc.return_value = {**ASSIGNMENT_RECORD, 'candidate_kind': 'apply'}
    assert client.post(BASE + '/assignments', json={**BODY, 'candidate_kind': 'hunt'}).status_code == 502


def test_revoke_rejects_unrelated_or_misattributed_response(api):
    client, _, _, rpc = api
    body = {'client_id': CLIENT, 'job_id': JOB, 'request_id': REQUEST, 'expected_revision': 1}
    revoked = {**ASSIGNMENT_RECORD, 'state': 'revoked', 'revision': 2, 'revoked_by': OWNER, 'revoked_at': STAMP}
    for bad in ({'job_id': OTHER}, {'revoked_by': OTHER}, {'state': 'active'}, {'id': OTHER}):
        rpc.return_value = {**revoked, **bad}
        assert client.post(A_PATH + '/revoke', json=body).status_code == 502


def test_interviewer_list_is_attributed_and_scoped(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    rpc.return_value = {'items': [ASSIGNMENT_RECORD], 'has_more': False}
    result = client.get('/module9/interviewer/assignments?candidate_kind=apply')
    assert result.status_code == 200 and result.json()['items'][0]['id'] == ASSIGNMENT
    assert rpc.call_args.args[1] == (INTERVIEWER, 'fictional-interviewer-token')
    for bad in ({'interviewer_id': OTHER}, {'candidate_kind': 'hunt'}, {'state': 'scope_unavailable'}):
        rpc.return_value = {'items': [{**ASSIGNMENT_RECORD, **bad}], 'has_more': False}
        assert client.get('/module9/interviewer/assignments?candidate_kind=apply').status_code == 502
    rpc.return_value = {'items': [ASSIGNMENT_RECORD, ASSIGNMENT_RECORD], 'has_more': False}
    assert client.get('/module9/interviewer/assignments?candidate_kind=apply').status_code == 502


def test_get_accepts_partial_evidence_without_fabricating_missing_scores(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    rpc.return_value = {'assignment': ASSIGNMENT_RECORD, 'interview': GUIDE, 'scorecard': SCORE}
    result = client.get(A_PATH + '?candidate_kind=apply')
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert result.json()['scorecard']['evaluations'] == [EVAL]
    assert len(result.json()['interview']['framework']['competencies']) == 2
    # Missing scorecard stays missing; it is never replaced by zero.
    rpc.return_value = {'assignment': ASSIGNMENT_RECORD, 'interview': GUIDE, 'scorecard': None}
    assert client.get(A_PATH + '?candidate_kind=apply').json()['scorecard'] is None


def test_get_rejects_unknown_competency_and_scope_mismatch(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    for result in [
        {'assignment': {**ASSIGNMENT_RECORD, 'interviewer_id': OTHER}, 'interview': GUIDE, 'scorecard': SCORE},
        {'assignment': ASSIGNMENT_RECORD, 'interview': {**GUIDE, 'id': OTHER}, 'scorecard': SCORE},
        {'assignment': ASSIGNMENT_RECORD, 'interview': {**GUIDE, 'status': 'cancelled'}, 'scorecard': SCORE},
        {'assignment': ASSIGNMENT_RECORD, 'interview': GUIDE, 'scorecard': {**SCORE, 'job_id': OTHER}},
        {'assignment': ASSIGNMENT_RECORD, 'interview': GUIDE, 'scorecard': {**SCORE, 'evaluations': [{**EVAL, 'competency_name': 'Unknown'}]}},
    ]:
        rpc.return_value = result
        assert client.get(A_PATH + '?candidate_kind=apply').status_code == 502


def test_score_submission_and_same_request_replay_are_exact(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    rpc.return_value = SCORE
    first = client.post(A_PATH + '/scorecards', json=SUBMIT)
    assert first.status_code == 200 and first.json()['revision'] == 1
    assert client.post(A_PATH + '/scorecards', json=SUBMIT).json() == first.json()
    assert rpc.call_args.args == ('m9_interviewer_submit', (INTERVIEWER, 'fictional-interviewer-token'), {
        'p_id': ASSIGNMENT, 'p_request_id': REQUEST, 'p_expected_revision': 0,
        'p_candidate_kind': 'apply', 'p_evaluations': [EVAL]})
    for bad in ({'request_id': OTHER}, {'actor_id': OTHER}, {'interviewer_id': OTHER}, {'revision': 2},
                {'evaluations': [{**EVAL, 'rating': 5}]}, {'candidate_kind': 'hunt'}):
        rpc.return_value = {**SCORE, **bad}
        assert client.post(A_PATH + '/scorecards', json=SUBMIT).status_code == 502


@pytest.mark.parametrize('change', [
    {'rating': True}, {'rating': 0}, {'rating': 6}, {'rating': 4.0}, {'evidence': '  '},
    {'evidence': '\u202e'}, {'competency_name': ''}, {'note': '\x00'}, {'extra': 'unexpected'},
])
def test_invalid_human_evaluations_fail_before_rpc(api, change):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    assert client.post(A_PATH + '/scorecards', json={**SUBMIT, 'evaluations': [{**EVAL, **change}]}).status_code == 422
    rpc.assert_not_called()


def test_duplicate_competencies_and_extra_input_fail_before_rpc(api):
    client, _, _, rpc = api
    assert client.post(A_PATH + '/scorecards', json={**SUBMIT, 'evaluations': [EVAL, EVAL]}).status_code == 422
    assert client.post(BASE + '/assignments', json={**BODY, 'interviewer_id': OTHER}).status_code == 422
    assert client.post(BASE + '/assignments', json={**BODY, 'id': '00000000-0000-0000-0000-000000000000'}).status_code == 422
    rpc.assert_not_called()


def test_history_and_owner_records_are_scoped_and_paginated(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    rpc.return_value = {'items': [SCORE], 'has_more': False}
    assert client.get(A_PATH + '/history?candidate_kind=apply').status_code == 200
    rpc.return_value = {'items': [{**SCORE, 'assignment_id': OTHER}], 'has_more': False}
    assert client.get(A_PATH + '/history?candidate_kind=apply').status_code == 502
    identity.return_value = (OWNER, 'fictional-recruiter-token')
    rpc.return_value = {'items': [SCORE], 'has_more': False}
    assert client.get(BASE + '/scorecards?candidate_kind=apply').status_code == 200
    rpc.return_value = {'items': [{**SCORE, 'client_id': OTHER}], 'has_more': False}
    assert client.get(BASE + '/scorecards?candidate_kind=apply').status_code == 502
    rpc.return_value = {'items': [ASSIGNMENT_RECORD], 'has_more': False}
    assert client.get(BASE + '/assignments?candidate_kind=apply').status_code == 200
    rpc.return_value = {'items': [{**ASSIGNMENT_RECORD, 'created_by': OTHER}], 'has_more': False}
    assert client.get(BASE + '/assignments?candidate_kind=apply').status_code == 502
    event = {'id': 1, 'assignment_id': ASSIGNMENT, 'client_id': CLIENT, 'job_id': JOB, 'interview_id': INTERVIEW,
             'interviewer_id': INTERVIEWER, 'action': 'score_submitted', 'actor_id': INTERVIEWER, 'revision': 1, 'created_at': STAMP}
    rpc.return_value = {'events': [event], 'has_more': False}
    assert client.get(BASE + '/assignments/history?candidate_kind=apply').status_code == 200
    for bad in ({'job_id': OTHER}, {'actor_id': OTHER}, {'actor_id': None}):
        rpc.return_value = {'events': [{**event, **bad}], 'has_more': False}
        assert client.get(BASE + '/assignments/history?candidate_kind=apply').status_code == 502
    rpc.return_value = {'events': [{**event, 'action': 'assigned', 'actor_id': OTHER}], 'has_more': False}
    assert client.get(BASE + '/assignments/history?candidate_kind=apply').status_code == 502


def test_malformed_or_oversized_pages_and_invalid_offsets_are_rejected(api):
    client, identity, _, rpc = api
    identity.return_value = (INTERVIEWER, 'fictional-interviewer-token')
    path = '/module9/interviewer/assignments?candidate_kind=apply'
    for bad in ({'items': [], 'has_more': 1}, {'items': [ASSIGNMENT_RECORD] * 26, 'has_more': False},
                {'items': [], 'has_more': False, 'unexpected': 'private'}, {'items': {}, 'has_more': False}):
        rpc.return_value = bad
        assert client.get(path).status_code == 502
    rpc.reset_mock()
    assert client.get(path + '&offset=-1').status_code == 422
    assert client.get(path + '&offset=1000001').status_code == 422
    rpc.assert_not_called()


def test_authorization_error_propagates_and_no_records_are_returned(api):
    client, _, _, rpc = api
    rpc.side_effect = HTTPException(404, 'Unavailable.')
    assert client.get(A_PATH + '?candidate_kind=apply').status_code == 404
    assert client.get(BASE + '/assignments?candidate_kind=apply').status_code == 404


def test_missing_identity_does_not_call_rpc(api):
    client, identity, _, rpc = api
    identity.side_effect = HTTPException(401, 'Sign in first.')
    assert client.get('/module9/interviewer/assignments?candidate_kind=apply').status_code == 401
    rpc.assert_not_called()


@pytest.fixture
def registered_api(cloud_app, monkeypatch):
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.setenv('INTERVIEW_DEV_ENABLED', 'true')
    monkeypatch.setenv('MODULE9_INTERVIEWER_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: True)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, 'fictional-owner-token'))
    return cloud_app, TestClient(cloud_app.app)


def test_registered_route_forwards_original_token_and_no_store(registered_api, monkeypatch):
    app, client = registered_api
    cloud = Mock(return_value=deepcopy(ASSIGNMENT_RECORD))
    monkeypatch.setattr(app, 'cloud', cloud)
    result = client.post(BASE + '/assignments', json=BODY)
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert cloud.call_args.args == ('POST', '/rest/v1/rpc/m9_interview_assign', 'fictional-owner-token')
    assert cloud.call_args.kwargs['json']['p_grant_id'] == GRANT


def test_registered_owner_recovery_works_without_hunt_or_interview_content(registered_api, monkeypatch):
    app, client = registered_api
    monkeypatch.delenv('HUNT_ENABLED', raising=False)
    monkeypatch.delenv('INTERVIEW_DEV_ENABLED', raising=False)
    metadata = {**ASSIGNMENT_RECORD, 'candidate_kind': 'hunt'}
    cloud = Mock(return_value={'items': [metadata], 'has_more': False})
    monkeypatch.setattr(app, 'cloud', cloud)
    result = client.get(BASE + '/assignments?candidate_kind=hunt')
    assert result.status_code == 200 and result.json()['items'][0]['id'] == ASSIGNMENT
    assert result.headers['cache-control'] == 'no-store'
    assert client.get(BASE + '/scorecards?candidate_kind=hunt').status_code == 503
    cloud.side_effect = HTTPException(404, 'Unavailable.')
    assert client.get(BASE + '/assignments?candidate_kind=hunt').status_code == 404


def test_registered_oversized_chunked_write_is_denied_before_auth(cloud_app, monkeypatch):
    identity = Mock(return_value=(OWNER, 'fictional-owner-token'))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: identity())
    cloud = Mock(); monkeypatch.setattr(cloud_app, 'cloud', cloud)
    result = TestClient(cloud_app.app).post(BASE + '/assignments',
        content=iter([b'x' * 40000, b'y' * 40000]), headers={'content-type': 'application/json'})
    assert result.status_code == 413
    identity.assert_not_called(); cloud.assert_not_called()


@pytest.mark.parametrize('path', ['m9_interview_assign', 'm9_interviewer_submit', 'm9_owner_interview_assignments'])
@pytest.mark.parametrize('status', [401, 403, 404, 409, 422, 429, 503])
def test_registered_rpc_errors_are_redacted_and_pt_codes_verified(cloud_app, monkeypatch, path, status):
    response = Mock(is_success=False, status_code=status)
    response.json.return_value = {'code': f'PT{status}', 'message': 'private upstream detail'}
    monkeypatch.setattr(cloud_app.httpx, 'request', lambda *_a, **_kw: response)
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/' + path, 'fictional-owner-token')
    assert error.value.status_code == status and 'private' not in str(error.value.detail)
    response.json.return_value = {'code': 'unexpected', 'message': 'private upstream detail'}
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/' + path, 'fictional-owner-token')
    assert error.value.status_code == (status if status in (401, 403) else 502)
    assert 'private' not in str(error.value.detail)
