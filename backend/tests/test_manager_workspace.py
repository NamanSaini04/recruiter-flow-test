"""Fictional isolated manager API tests; all database/Auth calls are mocked."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from uuid import uuid4
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manager_workspace import FeedbackInput

OWNER, MANAGER, OTHER, CLIENT, JOB, INVITE, CANDIDATE, REQUEST, RELEASE = [str(uuid4()) for _ in range(9)]
STAMP = datetime.now(timezone.utc)
ACCESS = {'id': INVITE, 'client_id': CLIENT, 'job_id': JOB, 'owner_id': OWNER, 'manager_id': MANAGER,
          'version': 1, 'state': 'pending', 'revision': 1, 'created_at': STAMP.isoformat(),
          'expires_at': (STAMP + timedelta(minutes=15)).isoformat()}
ACTIVE = {**ACCESS, 'state': 'active', 'revision': 2}
SNAPSHOT = {'client_id': CLIENT, 'job_id': JOB, 'version': 1, 'release_id': RELEASE, 'released_at': STAMP.isoformat(),
            'released_by': OWNER, 'draft_revision': 1, 'note': 'Fictional shortlist',
            'items': [{'kind': 'apply', 'id': CANDIDATE, 'label': 'Fictional applicant', 'note': '', 'assessment': None}]}
DATA = {'request_id': REQUEST, 'expected_revision': 0, 'candidate_kind': 'apply', 'candidate_id': CANDIDATE,
        'strengths': 'Fictional evidence', 'concerns': '', 'questions': 'A fictional question?'}
FEEDBACK = {'invitation_id': INVITE, 'candidate_kind': 'apply', 'candidate_id': CANDIDATE, 'revision': 1,
            'request_id': REQUEST, 'strengths': DATA['strengths'], 'concerns': '', 'questions': DATA['questions'],
            'actor_id': MANAGER, 'created_at': STAMP.isoformat()}
ROOT = f'/clients/{CLIENT}/jobs/{JOB}'


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app, 'require_manager_workspace', lambda: None)
    monkeypatch.setattr(cloud_app, 'require_owned_application_job', lambda *_: ({}, 'fictional-token'))
    monkeypatch.setattr(cloud_app, 'read_shortlist_release', lambda *_: cloud_app.ShortlistRelease.model_validate(SNAPSHOT))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, 'fictional-token'))
    return cloud_app, TestClient(cloud_app.app)


def test_default_off_and_isolated_runtime_required(cloud_app, monkeypatch):
    monkeypatch.delenv('MANAGER_WORKSPACE_DEV_ENABLED', raising=False)
    monkeypatch.setattr(cloud_app, 'require_isolated_recruiter_assessment_access', lambda: None)
    with pytest.raises(HTTPException) as error:
        cloud_app.require_manager_workspace()
    assert error.value.status_code == 503
    monkeypatch.setenv('MANAGER_WORKSPACE_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'require_isolated_recruiter_assessment_access', Mock(side_effect=HTTPException(503)))
    with pytest.raises(HTTPException): cloud_app.require_manager_workspace()


def test_opaque_offboarding_is_opt_in_signed_and_fails_closed(api, monkeypatch):
    app, client = api
    path = ROOT + '/manager-offboarding'
    rpc = Mock(return_value={'items':[{'id':INVITE,'state':'active','revision':2}], 'has_more':False})
    monkeypatch.setattr(app, 'manager_rpc', rpc)
    monkeypatch.delenv('MODULE9_MANAGER_OFFBOARDING_DEV_ENABLED', raising=False)
    assert client.get(path + '?version=1').status_code == 503
    rpc.assert_not_called()
    monkeypatch.setenv('MODULE9_MANAGER_OFFBOARDING_DEV_ENABLED', 'true')
    result = client.get(path + '?version=1&offset=50')
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert result.json() == {'items':[{'id':INVITE,'state':'active','revision':2}], 'has_more':False}
    rpc.assert_called_once_with('m9_manager_offboarding_list', (OWNER, 'fictional-token'),
        {'p_client_id':CLIENT,'p_job_id':JOB,'p_version':1,'p_offset':50})
    for bad in ({'items':[{'id':INVITE,'state':'active','revision':2,'manager_id':MANAGER}],'has_more':False},
                {'items':[{'id':INVITE,'state':'active','revision':True}],'has_more':False},
                {'items':[{'id':INVITE,'state':'active','revision':2}]*2,'has_more':False}):
        rpc.return_value = bad
        assert client.get(path + '?version=1').status_code == 502
    rpc.side_effect = HTTPException(404, 'Unavailable')
    assert client.get(path + '?version=1').status_code == 404
    assert client.get(path + '?version=0').status_code == 422


def test_opaque_offboarding_never_skips_manager_runtime_gate(api, monkeypatch):
    app, client = api
    monkeypatch.setenv('MODULE9_MANAGER_OFFBOARDING_DEV_ENABLED', 'true')
    monkeypatch.setattr(app, 'require_manager_workspace', Mock(side_effect=HTTPException(503, 'Unavailable')))
    rpc=Mock()
    monkeypatch.setattr(app, 'manager_rpc', rpc)
    assert client.get(ROOT + '/manager-offboarding?version=1').status_code == 503
    rpc.assert_not_called()


def test_opaque_offboarding_revoke_binds_request_revision_and_receipt(api, monkeypatch):
    app, client = api
    monkeypatch.setenv('MODULE9_MANAGER_OFFBOARDING_DEV_ENABLED', 'true')
    rpc=Mock(return_value={'id':INVITE,'state':'revoked','revision':3})
    monkeypatch.setattr(app, 'manager_rpc', rpc)
    path=ROOT + f'/manager-offboarding/{INVITE}/revoke'
    data={'expected_revision':2,'request_id':REQUEST}
    result=client.post(path,json=data)
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    rpc.assert_called_once_with('m9_manager_offboarding_revoke', (OWNER, 'fictional-token'),
        {'p_client_id':CLIENT,'p_job_id':JOB,'p_invite_id':INVITE,'p_expected_revision':2,'p_request_id':REQUEST})
    for bad in ({'id':OTHER,'state':'revoked','revision':3}, {'id':INVITE,'state':'active','revision':3},
                {'id':INVITE,'state':'revoked','revision':4}, {'id':INVITE,'state':'revoked','revision':3,'manager_id':MANAGER}):
        rpc.return_value=bad
        assert client.post(path,json=data).status_code == 502
    rpc.side_effect=HTTPException(409, 'Conflict')
    assert client.post(path,json=data).status_code == 409


def test_issue_returns_one_time_code_but_stores_only_digest(api, monkeypatch):
    app, client = api
    calls = []
    monkeypatch.setattr(app, 'manager_service_rpc', lambda name, user, payload: calls.append((name, payload)) or deepcopy(ACCESS))
    response = client.post(ROOT + '/manager-invitations', json={'invite_id': INVITE, 'manager_id': MANAGER, 'version': 1})
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    data = response.json(); assert data['invitation']['manager_id'] == MANAGER
    code = data['code']; invitation, digest = app._manager_invitation_parts(code)
    assert str(invitation) == INVITE and calls[0][1]['p_digest'] == digest
    assert code not in str(calls) and code.split('.', 1)[1] not in str(calls)
    assert response.json()['invitation'].get('p_digest') is None


def test_malformed_and_self_invitation_rejected_without_database(api, monkeypatch):
    app, client = api; service = Mock(); monkeypatch.setattr(app, 'manager_service_rpc', service)
    for body in ({'invite_id': INVITE, 'manager_id': OWNER, 'version': 1},
                 {'invite_id': INVITE, 'manager_id': MANAGER, 'version': True},
                 {'invite_id': INVITE, 'manager_id': MANAGER, 'version': 1, 'extra': 'x'}):
        assert client.post(ROOT + '/manager-invitations', json=body).status_code == 422
    service.assert_not_called()


def test_invite_does_not_bypass_the_released_snapshot_runtime_gates(api, monkeypatch):
    app, client = api; service = Mock()
    monkeypatch.setattr(app, 'manager_service_rpc', service)
    monkeypatch.setattr(app, 'read_shortlist_release', Mock(side_effect=HTTPException(503, 'Unavailable.')))
    response = client.post(ROOT + '/manager-invitations', json={'invite_id': INVITE, 'manager_id': MANAGER, 'version': 1})
    assert response.status_code == 503
    service.assert_not_called()


def test_redeem_requires_matching_authenticated_manager_and_never_forwards_secret(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    calls = []
    monkeypatch.setattr(app, 'manager_service_rpc', lambda name, user, payload: calls.append((name, user, payload)) or deepcopy(ACTIVE))
    code = INVITE + '.' + 'A' * 43
    response = client.post('/manager/invitations/redeem', json={'code': code})
    assert response.status_code == 200 and response.json()['state'] == 'active'
    assert code not in str(calls) and code.split('.', 1)[1] not in str(calls)
    assert len(calls[0][2]['p_digest']) == 64
    calls.clear()
    response = client.post('/manager/invitations/redeem', json={'code': 'A' * 80})
    assert response.status_code == 422 and not calls
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (OTHER, 'other-token'))
    assert client.post('/manager/invitations/redeem', json={'code': code}).status_code == 502


def test_manager_reads_only_its_exact_granted_immutable_release(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    raw = {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)}
    monkeypatch.setattr(app, 'manager_rpc', lambda *_: deepcopy(raw))
    response = client.get('/manager/grants/' + INVITE)
    assert response.status_code == 200
    assert response.json()['release'] == app.ShortlistRelease.model_validate(SNAPSHOT).model_dump(mode='json')
    assert response.headers['cache-control'] == 'no-store'
    for change in ({'manager_id': OTHER}, {'state': 'revoked'}, {'version': 2}, {'job_id': str(uuid4())}, {'owner_id': OTHER}):
        raw['access'] = {**ACTIVE, **change}
        assert client.get('/manager/grants/' + INVITE).status_code == 502
    raw['access'] = deepcopy(ACTIVE); raw['release']['items'][0]['id'] = str(uuid4())
    raw['release']['version'] = 2
    assert client.get('/manager/grants/' + INVITE).status_code == 502


@pytest.mark.parametrize('fmt,mime,magic', [
    ('pdf', 'application/pdf', b'%PDF'),
    ('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', b'PK'),
])
def test_manager_export_uses_authorized_exact_snapshot(api, monkeypatch, fmt, mime, magic):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    raw = {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)}
    calls = []
    monkeypatch.setattr(app, 'manager_rpc', lambda name, user, payload: calls.append((name, user, payload)) or deepcopy(raw))
    response = client.get(f'/manager/grants/{INVITE}/export?format={fmt}')
    assert response.status_code == 200 and response.content.startswith(magic)
    assert response.headers['content-type'] == mime
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['content-disposition'] == f'attachment; filename="shortlist-v1.{fmt}"'
    assert calls == [('manager_get_release', (MANAGER, 'fictional-manager-token'), {'p_invite_id': INVITE})]
    for change in ({'manager_id': OTHER}, {'state': 'revoked'}, {'version': 2}, {'job_id': OTHER}):
        raw['access'] = {**ACTIVE, **change}
        assert client.get(f'/manager/grants/{INVITE}/export?format={fmt}').status_code == 502
    monkeypatch.setattr(app, 'manager_rpc', Mock(side_effect=HTTPException(404, 'Unavailable')))
    assert client.get(f'/manager/grants/{INVITE}/export?format={fmt}').status_code == 404
    assert client.get(f'/manager/grants/{INVITE}/export?format=html').status_code == 422


def test_manager_export_fails_closed_when_disabled_or_at_capacity(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    monkeypatch.setattr(app, 'require_manager_workspace', Mock(side_effect=HTTPException(503, 'Unavailable')))
    assert client.get(f'/manager/grants/{INVITE}/export?format=pdf').status_code == 503
    assert app._shortlist_export_capacity.acquire(blocking=False)
    assert app._shortlist_export_capacity.acquire(blocking=False)
    try:
        result = client.get(f'/manager/grants/{INVITE}/export?format=pdf')
        assert result.status_code == 429 and result.headers['cache-control'] == 'no-store'
    finally:
        app._shortlist_export_capacity.release()
        app._shortlist_export_capacity.release()


def test_feedback_is_bounded_structured_and_revision_bound(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    calls = []
    def rpc(name, user, payload):
        calls.append((name, payload))
        return {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)} if name == 'manager_get_release' else deepcopy(FEEDBACK)
    monkeypatch.setattr(app, 'manager_rpc', rpc)
    path = '/manager/grants/' + INVITE + '/feedback'
    result = client.post(path, json=DATA)
    assert result.status_code == 200 and result.json()['revision'] == 1
    assert calls[1][1]['p_expected_revision'] == 0 and calls[1][1]['p_candidate_id'] == CANDIDATE
    calls.clear()
    assert client.post(path, json={**DATA, 'candidate_id': OTHER}).status_code == 404
    assert [call[0] for call in calls] == ['manager_get_release']
    for changes in ({'strengths': '', 'questions': ''}, {'strengths': '\u202e'}, {'expected_revision': True}, {'questions': 'x' * 2001}):
        with pytest.raises(ValidationError): FeedbackInput.model_validate({**DATA, **changes})
    monkeypatch.setattr(app, 'manager_rpc', lambda name, *_: {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)} if name == 'manager_get_release' else {**FEEDBACK, 'actor_id': OTHER})
    assert client.post(path, json=DATA).status_code == 502


def test_manager_feedback_list_cannot_mix_candidates_or_actors(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    def rpc(name, *_args):
        return {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)} if name == 'manager_get_release' else {'items': [deepcopy(FEEDBACK)]}
    monkeypatch.setattr(app, 'manager_rpc', rpc)
    path = '/manager/grants/' + INVITE + '/feedback'
    assert client.get(path).status_code == 200
    monkeypatch.setattr(app, 'manager_rpc', lambda name, *_: {'access': deepcopy(ACTIVE), 'release': deepcopy(SNAPSHOT)} if name == 'manager_get_release' else {'items': [{**FEEDBACK, 'candidate_id': OTHER}]})
    assert client.get(path).status_code == 502


def test_owner_feedback_and_history_are_bound_to_assigned_release_and_actor(api, monkeypatch):
    app, client = api
    event = {'id': 1, 'invitation_id': INVITE, 'action': 'feedback', 'actor_id': MANAGER,
             'candidate_kind': 'apply', 'candidate_id': CANDIDATE, 'revision': 1, 'created_at': STAMP.isoformat()}
    def rpc(name, *_args):
        if name == 'manager_list_access': return {'items': [deepcopy(ACTIVE)]}
        if name == 'manager_owner_feedback': return {'items': [deepcopy(FEEDBACK)]}
        if name == 'manager_owner_history': return {'events': [deepcopy(event)]}
        raise AssertionError(name)
    monkeypatch.setattr(app, 'manager_owner_rpc', rpc)
    assert client.get(ROOT + '/manager-feedback?version=1').status_code == 200
    assert client.get(ROOT + '/manager-history?version=1').status_code == 200
    event['actor_id'] = OTHER
    assert client.get(ROOT + '/manager-history?version=1').status_code == 502
    event['actor_id'] = MANAGER; event['candidate_id'] = OTHER
    assert client.get(ROOT + '/manager-history?version=1').status_code == 502


def test_manager_list_rejects_foreign_or_revoked_grants(api, monkeypatch):
    app, client = api
    monkeypatch.setitem(app.app.dependency_overrides, app.identity, lambda: (MANAGER, 'fictional-manager-token'))
    raw = {'items': [deepcopy(ACTIVE)]}
    monkeypatch.setattr(app, 'manager_rpc', lambda *_: deepcopy(raw))
    assert client.get('/manager/grants').status_code == 200
    raw['items'][0]['manager_id'] = OTHER
    assert client.get('/manager/grants').status_code == 502
    raw['items'][0] = {**ACTIVE, 'state': 'revoked'}
    assert client.get('/manager/grants').status_code == 502


def test_metadata_revoke_owner_check_does_not_require_active_job(api, monkeypatch):
    app, _ = api
    monkeypatch.setattr(app, 'require_application_link_mode', lambda: None)
    monkeypatch.setattr(app, 'client_access', lambda *_: None)
    rows = Mock(return_value=[{'id': JOB, 'client_id': CLIENT, 'owner_id': OWNER}])
    monkeypatch.setattr(app, 'rows', rows)
    upstream = Mock(return_value={'items': []}); monkeypatch.setattr(app, 'cloud', upstream)
    result = app.manager_owner_rpc('manager_list_access', app.UUID(CLIENT), app.UUID(JOB), (OWNER, 'fictional-token'), {'p_version': 1})
    assert result == {'items': []} and upstream.call_count == 1
    rows.return_value = [{'id': JOB, 'client_id': CLIENT, 'owner_id': OTHER}]
    with pytest.raises(HTTPException) as error:
        app.manager_owner_rpc('manager_revoke_access', app.UUID(CLIENT), app.UUID(JOB), (OWNER, 'fictional-token'))
    assert error.value.status_code == 404 and upstream.call_count == 1
def test_upstream_manager_errors_are_redacted_and_manager_routes_are_body_bounded(cloud_app, monkeypatch):
    import httpx
    monkeypatch.setattr(cloud_app.httpx, 'request', lambda *a, **k: httpx.Response(409, json={'code':'PT409','message':'private-marker'}))
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/manager_write_feedback', 'fictional-token', json={})
    assert error.value.status_code == 409 and 'private-marker' not in str(error.value.detail)
    with TestClient(cloud_app.app) as client:
        response = client.post('/manager/invitations/redeem', content=b'x' * 65537, headers={'content-type':'application/json'})
        assert response.status_code == 413
