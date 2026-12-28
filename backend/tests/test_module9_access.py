"""Fictional Module 9 API checks; Auth and PostgREST are mocked."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ADMIN, OTHER, SUBJECT, CLIENT, JOB, GRANT, REQUEST, SESSION = [str(uuid4()) for _ in range(8)]
STAMP = datetime.now(timezone.utc).isoformat()
DATA = {'id': GRANT, 'request_id': REQUEST, 'subject_id': SUBJECT, 'client_id': CLIENT,
        'job_id': JOB, 'role_name': 'hiring_manager', 'release_version': 1}
ROW = {'id': GRANT, 'subject_id': SUBJECT, 'client_id': CLIENT, 'job_id': JOB,
       'role_name': 'hiring_manager', 'release_version': 1, 'state': 'active', 'revision': 1,
       'created_by': ADMIN, 'created_at': STAMP, 'revoked_by': None, 'revoked_at': None}
REVOKED = {**ROW, 'state': 'revoked', 'revision': 2, 'revoked_by': ADMIN, 'revoked_at': STAMP}
EVENT = {'id': 1, 'actor_id': ADMIN, 'subject_id': SUBJECT, 'action': 'grant', 'grant_id': GRANT,
         'client_id': CLIENT, 'job_id': JOB, 'role_name': 'hiring_manager', 'release_version': 1, 'created_at': STAMP}


def token(**changes):
    claims = {'sub': ADMIN, 'session_id': SESSION, 'role': 'authenticated', 'aal': 'aal2', 'exp': int(time.time()) + 600}
    claims.update(changes)
    return jwt.encode(claims, 'fictional-test-signing-key-32-bytes', algorithm='HS256')


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: True)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (ADMIN, token()))
    return cloud_app, TestClient(cloud_app.app)


def test_disabled_by_default_before_auth_and_never_enabled_by_flag_alone(cloud_app, monkeypatch):
    identity = Mock(return_value=(ADMIN, token()))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, identity)
    monkeypatch.delenv('MODULE9_ACCESS_DEV_ENABLED', raising=False)
    cloud = Mock(); monkeypatch.setattr(cloud_app, 'cloud', cloud)
    client = TestClient(cloud_app.app)
    assert client.get(f'/module9/access/grants?client_id={CLIENT}&job_id={JOB}').status_code == 503
    identity.assert_not_called(); cloud.assert_not_called()
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: False)
    assert client.get(f'/module9/access/grants?client_id={CLIENT}&job_id={JOB}').status_code == 503
    identity.assert_not_called(); cloud.assert_not_called()


@pytest.mark.parametrize('changes', [
    {'aal': 'aal1'}, {'aal': None}, {'sub': OTHER}, {'role': 'service_role'}, {'session_id': 'not-a-uuid'},
    {'session_id': '00000000-0000-0000-0000-000000000000'}, {'exp': 1}, {'exp': 'invalid'},
])
def test_api_rejects_non_admin_assurance_claims_before_rpc(api, monkeypatch, changes):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (ADMIN, token(**changes)))
    cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    assert client.post('/module9/access/grants', json=DATA).status_code == 403
    cloud.assert_not_called()


def test_grant_validates_exact_scope_and_forwards_the_same_user_jwt(api, monkeypatch):
    app, client = api; calls = []
    monkeypatch.setattr(app, 'cloud', lambda *args, **kwargs: calls.append((args, kwargs)) or deepcopy(ROW))
    response = client.post('/module9/access/grants', json=DATA)
    assert response.status_code == 200 and response.json()['id'] == GRANT
    assert response.headers['cache-control'] == 'no-store'
    assert calls[0][0][0:2] == ('POST', '/rest/v1/rpc/m9_access_grant')
    assert jwt.decode(calls[0][0][2], options={'verify_signature': False})['sub'] == ADMIN
    assert calls[0][1]['json']['p_release_version'] == 1
    for change in ({'subject_id': OTHER}, {'client_id': str(uuid4())}, {'job_id': str(uuid4())},
                   {'release_version': 2}, {'created_by': OTHER}, {'id': str(uuid4())}):
        monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {**ROW, **change})
        assert client.post('/module9/access/grants', json=DATA).status_code == 502


def test_recruiter_provisioning_requires_explicit_admin_and_exact_job_scope(api, monkeypatch):
    app, client = api
    data = {**DATA, 'role_name': 'recruiter', 'release_version': None}
    row = {**ROW, 'role_name': 'recruiter', 'release_version': None}
    cloud = Mock(return_value=row)
    monkeypatch.setattr(app, 'cloud', cloud)
    response = client.post('/module9/access/grants', json=data)
    assert response.status_code == 200 and response.json()['subject_id'] == SUBJECT
    payload = cloud.call_args.kwargs['json']
    assert (payload['p_subject_id'], payload['p_client_id'], payload['p_job_id'], payload['p_role_name']) == (SUBJECT, CLIENT, JOB, 'recruiter')
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (ADMIN, token(aal='aal1')))
    cloud.reset_mock()
    assert client.post('/module9/access/grants', json=data).status_code == 403
    cloud.assert_not_called()


def test_cannot_submit_admin_or_unscoped_and_malformed_grants(api, monkeypatch):
    app, client = api; cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    for change in ({'role_name': 'admin'}, {'release_version': None}, {'release_version': True},
                   {'role_name': 'interviewer', 'release_version': 1},
                   {'id': '00000000-0000-0000-0000-000000000000'}, {'extra': 'x'}):
        assert client.post('/module9/access/grants', json={**DATA, **change}).status_code == 422
    cloud.assert_not_called()


def test_revocation_and_job_scoped_listing_fail_closed_on_bad_upstream(api, monkeypatch):
    app, client = api
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: deepcopy(REVOKED))
    payload = {'client_id': CLIENT, 'job_id': JOB, 'request_id': REQUEST, 'expected_revision': 1}
    path = '/module9/access/grants/' + GRANT + '/revoke'
    assert client.post(path, json=payload).status_code == 200
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {**REVOKED, 'revoked_by': OTHER})
    assert client.post(path, json=payload).status_code == 502
    assert client.post(path, json={**payload, 'expected_revision': True}).status_code == 422
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'items': [deepcopy(ROW)], 'has_more': False})
    response = client.get(f'/module9/access/grants?client_id={CLIENT}&job_id={JOB}')
    assert response.status_code == 200 and response.json()['legacy_routes_enforced'] is False
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'items': [{**ROW, 'state': 'scope_unavailable'}], 'has_more': False})
    response = client.get(f'/module9/access/grants?client_id={CLIENT}&job_id={JOB}')
    assert response.status_code == 200 and response.json()['items'][0]['state'] == 'scope_unavailable'
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'items': [{**ROW, 'client_id': str(uuid4())}], 'has_more': False})
    assert client.get(f'/module9/access/grants?client_id={CLIENT}&job_id={JOB}').status_code == 502


def test_history_is_attributed_and_cannot_mix_job_scopes(api, monkeypatch):
    app, client = api
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [deepcopy(EVENT)], 'has_more': False})
    response = client.get(f'/module9/access/history?client_id={CLIENT}&job_id={JOB}')
    assert response.status_code == 200 and response.json()['events'][0]['actor_id'] == ADMIN
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [{**EVENT, 'action': 'scope_detached', 'actor_id': None}], 'has_more': False})
    assert client.get(f'/module9/access/history?client_id={CLIENT}&job_id={JOB}').status_code == 200
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [{**EVENT, 'action': 'scope_detached'}], 'has_more': False})
    assert client.get(f'/module9/access/history?client_id={CLIENT}&job_id={JOB}').status_code == 502
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [{**EVENT, 'job_id': str(uuid4())}], 'has_more': False})
    assert client.get(f'/module9/access/history?client_id={CLIENT}&job_id={JOB}').status_code == 502


def test_oversized_chunked_body_is_rejected_before_auth_or_rpc(cloud_app, monkeypatch):
    identity = Mock(return_value=(ADMIN, token()))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, identity)
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    cloud = Mock(); monkeypatch.setattr(cloud_app, 'cloud', cloud)
    result = TestClient(cloud_app.app).post('/module9/access/grants', content=iter([b'x' * 5000, b'y' * 5000]),
                                            headers={'content-type': 'application/json'})
    assert result.status_code == 413
    identity.assert_not_called(); cloud.assert_not_called()


@pytest.mark.parametrize('status', [404, 409, 422, 429, 503])
def test_rpc_error_mapping_is_redacted_and_requires_the_expected_pt_code(cloud_app, monkeypatch, status):
    response = Mock(is_success=False, status_code=status)
    response.json.return_value = {'code': f'PT{status}', 'message': 'private upstream details'}
    monkeypatch.setattr(cloud_app.httpx, 'request', lambda *_a, **_k: response)
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/m9_access_list', token())
    assert error.value.status_code == status and 'private' not in str(error.value.detail)
    response.json.return_value = {'code': 'unexpected', 'message': 'private upstream details'}
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/m9_access_list', token())
    assert error.value.status_code == 502 and 'private' not in str(error.value.detail)
