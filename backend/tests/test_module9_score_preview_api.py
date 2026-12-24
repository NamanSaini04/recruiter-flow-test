"""Fictional responses; the backing authorization is tested separately."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

CLIENT, JOB, APP, HUNT, OWNER, INC = [str(uuid4()) for _ in range(6)]
PATH = f'/clients/{CLIENT}/jobs/{JOB}/comparison/overall-preview'
SELECTED = [{'kind': 'apply', 'id': APP}, {'kind': 'hunt', 'id': HUNT}]
WEIGHTS = {'cv':'30','questionnaire':'10','psychometric':'25','interview':'35'}
RESULT = {'client_id': CLIENT, 'job_id': JOB, 'configured': True,
          'settings': {'incarnation_id': INC, 'revision': 1, 'weights': WEIGHTS}, 'candidates': SELECTED}

@pytest.fixture
def api(cloud_app, monkeypatch):
    for name in ('MODULE9_ACCESS_DEV_ENABLED','MODULE9_STAGE_SETTINGS_DEV_ENABLED','MODULE9_SCORE_PREVIEW_DEV_ENABLED'):
        monkeypatch.setenv(name, 'true')
    monkeypatch.setenv('HUNT_ENABLED', 'true')
    monkeypatch.setattr(cloud_app, 'is_isolated_assessment_runtime', lambda *_: True)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER,'fictional-token'))
    return cloud_app, TestClient(cloud_app.app)

def test_gates_and_isolation_precede_identity(api, monkeypatch):
    app, client = api
    identity = Mock(); monkeypatch.setitem(app.app.dependency_overrides, app.identity, identity)
    cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    for name in ('MODULE9_ACCESS_DEV_ENABLED','MODULE9_STAGE_SETTINGS_DEV_ENABLED','MODULE9_SCORE_PREVIEW_DEV_ENABLED'):
        monkeypatch.setenv(name, 'false')
        assert client.post(PATH, json={'candidates':SELECTED}).status_code == 503
        monkeypatch.setenv(name, 'true')
    monkeypatch.setattr(app, 'is_isolated_assessment_runtime', lambda *_: False)
    assert client.post(PATH, json={'candidates':SELECTED}).status_code == 503
    identity.assert_not_called(); cloud.assert_not_called()

@pytest.mark.parametrize('items', [[], SELECTED[:1], SELECTED * 3,
    [SELECTED[0], SELECTED[0]], [SELECTED[0], {**SELECTED[0], 'id': APP.upper()}],
    [SELECTED[0], {'kind':'hunt','id':HUNT,'score':70}],
    [SELECTED[0], {'kind':'other','id':HUNT}],
    [SELECTED[0], {'kind':'hunt','id':'00000000-0000-0000-0000-000000000000'}]])
def test_bad_selections_do_not_reach_database(api, monkeypatch, items):
    app, client = api; cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    assert client.post(PATH, json={'candidates':items}).status_code == 422
    cloud.assert_not_called()

def test_current_version_is_forwarded_and_all_scores_unavailable(api, monkeypatch):
    app, client = api; calls = []
    monkeypatch.setattr(app, 'cloud', lambda *a, **kw: calls.append((a,kw)) or deepcopy(RESULT))
    response = client.post(PATH, json={'candidates': SELECTED})
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert calls[0][0][:3] == ('POST','/rest/v1/rpc/m9_score_availability_preview','fictional-token')
    assert calls[0][1]['json']['p_items'] == SELECTED
    result = response.json()
    assert result['settings'] == RESULT['settings']
    for candidate in result['candidates']:
        assert candidate['overall_score'] is None
        assert candidate['stages'] == [{'stage':s,'availability':'unavailable','score':None} for s in WEIGHTS]
        assert 'completed' not in str(candidate) and 'rank' not in str(candidate)

def test_unconfigured_is_not_defaulted_and_malformed_data_fails_closed(api, monkeypatch):
    app, client = api
    unconfigured = {**RESULT, 'configured':False, 'settings':None}
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: deepcopy(unconfigured))
    assert client.post(PATH, json={'candidates':SELECTED}).json()['settings'] is None
    for change in ({'client_id':str(uuid4())}, {'job_id':str(uuid4())}, {'candidates':SELECTED[::-1]},
                   {'settings':None}, {'settings':{'incarnation_id': INC, 'revision':2,'weights':{**WEIGHTS,'cv':'31'}}},
                   {'rank':1}, {'configured':1}):
        monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {**deepcopy(RESULT), **change})
        assert client.post(PATH, json={'candidates':SELECTED}).status_code == 502

def test_request_size_is_bounded_before_identity(api, monkeypatch):
    app, client = api; identity = Mock(); monkeypatch.setitem(app.app.dependency_overrides, app.identity, identity)
    response = client.post(PATH, content=iter([b'x'*3000,b'y'*3000]), headers={'content-type':'application/json'})
    assert response.status_code == 413
    identity.assert_not_called()


def test_hunt_runtime_gate_is_checked_before_db(api, monkeypatch):
    app, client = api; cloud = Mock(); monkeypatch.setattr(app, 'cloud', cloud)
    monkeypatch.delenv('HUNT_ENABLED', raising=False)
    assert client.post(PATH, json={'candidates':SELECTED}).status_code == 503
    cloud.assert_not_called()


def test_apply_only_preview_does_not_require_hunt_runtime(api, monkeypatch):
    app, client = api
    monkeypatch.delenv('HUNT_ENABLED', raising=False)
    selected = [SELECTED[0], {'kind':'apply','id':str(uuid4())}]
    monkeypatch.setattr(app, 'cloud', lambda *_a, **_k: {**deepcopy(RESULT), 'candidates':selected})
    assert client.post(PATH, json={'candidates':selected}).status_code == 200
