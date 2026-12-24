"""Fictional registered API tests; no Auth or PostgREST network calls."""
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
ADMIN, OTHER, CLIENT, JOB, REQUEST, SESSION = [str(uuid4()) for _ in range(6)]
STAMP = datetime.now(timezone.utc).isoformat()
WEIGHTS = {'cv': '30', 'questionnaire': '10', 'psychometric': '25', 'interview': '35'}
SNAP = {'revision': 2, 'weights': WEIGHTS, 'actor_id': ADMIN, 'created_at': STAMP}
JOB_SNAP = {**SNAP, 'client_id': CLIENT, 'job_id': JOB, 'source_default_revision': 1}
BODY = {'expected_revision': 1, 'request_id': REQUEST, 'weights': WEIGHTS}
JOB_PATH = f'/module9/stage-settings/clients/{CLIENT}/jobs/{JOB}'


def token(**changes):
    claims = {'sub': ADMIN, 'session_id': SESSION, 'role': 'authenticated', 'aal': 'aal2', 'exp': int(time.time()) + 600}
    claims.update(changes)
    return jwt.encode(claims, 'fictional-test-signing-key-32-bytes', algorithm='HS256')


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.setenv('MODULE9_STAGE_SETTINGS_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: True)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (ADMIN, token()))
    return cloud_app, TestClient(cloud_app.app)


def test_both_gates_and_isolated_runtime_required_before_identity(cloud_app, monkeypatch):
    identity = Mock(return_value=(ADMIN, token()))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, identity)
    cloud = Mock(); monkeypatch.setattr(cloud_app, 'cloud', cloud)
    monkeypatch.setenv('MODULE9_ACCESS_DEV_ENABLED', 'true')
    monkeypatch.delenv('MODULE9_STAGE_SETTINGS_DEV_ENABLED', raising=False)
    client = TestClient(cloud_app.app)
    assert client.get('/module9/stage-settings/defaults').status_code == 503
    monkeypatch.setenv('MODULE9_STAGE_SETTINGS_DEV_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: False)
    assert client.get('/module9/stage-settings/defaults').status_code == 503
    identity.assert_not_called(); cloud.assert_not_called()


@pytest.mark.parametrize('change', [30, True, 30.0, '30e0', '030', '30.000000000000000000000000001', '0.' + '0' * 257])
def test_strict_weight_input_is_rejected(api, monkeypatch, change):
    app, client = api; cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    assert client.post('/module9/stage-settings/defaults', json={**BODY, 'weights': {**WEIGHTS, 'cv': change}}).status_code == 422
    cloud.assert_not_called()


def test_default_write_canonicalizes_and_verifies_actor_weights_and_version(api, monkeypatch):
    app, client = api; calls = []
    monkeypatch.setattr(app, 'cloud', lambda *a, **k: calls.append((a, k)) or {'snapshot': deepcopy(SNAP), 'changed': True, 'replayed': False})
    result = client.post('/module9/stage-settings/defaults', json={**BODY, 'weights': {**WEIGHTS, 'cv': '30.00'}})
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert calls[0][0][:2] == ('POST', '/rest/v1/rpc/m9_stage_set_defaults')
    assert calls[0][1]['json']['p_weights']['cv'] == '30'
    assert jwt.decode(calls[0][0][2], options={'verify_signature': False})['sub'] == ADMIN
    for change in ({'actor_id': OTHER}, {'revision': 3}, {'weights': {**WEIGHTS, 'cv': '40'}}):
        monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'snapshot': {**SNAP, **change}, 'changed': True, 'replayed': False})
        assert client.post('/module9/stage-settings/defaults', json=BODY).status_code == 502
    # A no-op returns the current historical version, whose actor can differ.
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'snapshot': {**SNAP, 'revision': 1, 'actor_id': OTHER}, 'changed': False, 'replayed': True})
    assert client.post('/module9/stage-settings/defaults', json=BODY).status_code == 200


def test_job_scope_unconfigured_and_history_are_checked(api, monkeypatch):
    app, client = api
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'configured': False, 'snapshot': None})
    assert client.get(JOB_PATH).json() == {'configured': False, 'snapshot': None}
    assert client.get(JOB_PATH + '?revision=1').status_code == 502
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'snapshot': deepcopy(JOB_SNAP), 'changed': True, 'replayed': False})
    assert client.post(JOB_PATH, json=BODY).status_code == 200
    for change in ({'client_id': OTHER}, {'job_id': OTHER}, {'actor_id': OTHER}):
        monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'snapshot': {**JOB_SNAP, **change}, 'changed': True, 'replayed': False})
        assert client.post(JOB_PATH, json=BODY).status_code == 502
    event = {'id': 1, 'actor_id': ADMIN, 'operation': 'job_update', 'client_id': CLIENT, 'job_id': JOB, 'previous_revision': 1, 'revision': 2, 'created_at': STAMP}
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [event], 'has_more': False})
    path = f'/module9/stage-settings/history?client_id={CLIENT}&job_id={JOB}'
    assert client.get(path).status_code == 200
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {'events': [{**event, 'job_id': OTHER}], 'has_more': False})
    assert client.get(path).status_code == 502


def test_oversized_chunked_body_is_rejected_before_auth(cloud_app, monkeypatch):
    identity = Mock(return_value=(ADMIN, token()))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, identity)
    cloud = Mock(); monkeypatch.setattr(cloud_app, 'cloud', cloud)
    result = TestClient(cloud_app.app).post('/module9/stage-settings/defaults', content=iter([b'x' * 3000, b'y' * 3000]), headers={'content-type': 'application/json'})
    assert result.status_code == 413
    identity.assert_not_called(); cloud.assert_not_called()


@pytest.mark.parametrize('status', [401, 403, 404, 409, 422, 429, 503])
def test_rpc_mapping_is_redacted_and_requires_exact_pt_code(cloud_app, monkeypatch, status):
    response = Mock(is_success=False, status_code=status)
    response.json.return_value = {'code': f'PT{status}', 'message': 'private upstream details'}
    monkeypatch.setattr(cloud_app.httpx, 'request', lambda *_a, **_k: response)
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/m9_stage_get_defaults', token())
    assert error.value.status_code == status and 'private' not in str(error.value.detail)
    response.json.return_value = {'code': 'unexpected', 'message': 'private upstream details'}
    with pytest.raises(HTTPException) as error:
        cloud_app.cloud('POST', '/rest/v1/rpc/m9_stage_get_defaults', token())
    assert error.value.status_code == (status if status in (401, 403) else 502) and 'private' not in str(error.value.detail)
