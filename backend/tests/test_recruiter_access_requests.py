"""Fictional access requests; no external services."""
import httpx
import pytest
from fastapi.testclient import TestClient

PAYLOAD = {"full_name": " Fictional Recruiter ", "work_email": "RECRUITER@example.com", "company_name": "Fictional Company", "organisation_type": "Agency"}

@pytest.fixture
def access(cloud_app, monkeypatch):
    monkeypatch.setenv("RECRUITER_ACCESS_REQUESTS_ENABLED", "true")
    monkeypatch.setenv("SUPABASE_RECRUITER_REQUEST_SERVICE_KEY", "sb_secret_test_only")
    calls = []
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(200, json=True)
    monkeypatch.setattr(httpx, "request", send)
    with TestClient(cloud_app.app) as client:
        yield client, cloud_app, calls

def test_submission_normalized_and_non_enumerating(access):
    client, _, calls = access
    result = client.post('/recruiter-access-requests', json=PAYLOAD)
    assert result.status_code == 202 and result.json() == {'status': 'received'}
    assert result.headers['cache-control'] == 'no-store'
    assert calls[0][1].endswith('/rpc/submit_recruiter_access_request')
    assert calls[0][2]['json'] == {'p_name': 'Fictional Recruiter', 'p_email': 'recruiter@example.com', 'p_company': 'Fictional Company', 'p_organisation_type': 'Agency'}
    assert calls[0][2]['follow_redirects'] is False and calls[0][2]['trust_env'] is False

@pytest.mark.parametrize('patch', [ {'work_email': 'invalid'}, {'full_name': 'bad\u202ename'}, {'company_name': ' '}, {'organisation_type': 'x'*161}, {'role': 'admin'} ])
def test_invalid_request_never_reaches_service(access, patch):
    client, _, calls = access
    assert client.post('/recruiter-access-requests', json={**PAYLOAD, **patch}).status_code == 422
    assert not calls

def test_disabled_and_oversized_requests_fail_closed(access, monkeypatch):
    client, _, calls = access
    monkeypatch.delenv('RECRUITER_ACCESS_REQUESTS_ENABLED')
    assert client.post('/recruiter-access-requests', json=PAYLOAD).status_code == 503
    monkeypatch.setenv('RECRUITER_ACCESS_REQUESTS_ENABLED', 'true')
    assert client.post('/recruiter-access-requests', content=b'x'*4097, headers={'content-type': 'application/json'}).status_code == 413
    assert not calls

def test_rate_limit_denies_sixth_request(access):
    client, _, calls = access
    for _ in range(5): assert client.post('/recruiter-access-requests', json=PAYLOAD).status_code == 202
    assert client.post('/recruiter-access-requests', json=PAYLOAD).status_code == 429
    assert len(calls) == 5

def test_upstream_failure_is_not_reported_as_success(access, monkeypatch):
    client, _, _ = access
    monkeypatch.setattr(httpx, 'request', lambda *a, **k: httpx.Response(500, json={}))
    assert client.post('/recruiter-access-requests', json=PAYLOAD).status_code == 503

def test_staging_requires_origin_and_keeps_other_gate_closed(staging_app, monkeypatch):
    monkeypatch.setenv('RECRUITER_ACCESS_REQUESTS_ENABLED', 'true')
    monkeypatch.setenv('SUPABASE_RECRUITER_REQUEST_SERVICE_KEY', 'sb_secret_test_only')
    monkeypatch.setattr(httpx, 'request', lambda *a, **k: httpx.Response(200, json=True))
    client = staging_app.client
    assert client.post('/recruiter-access-requests', json=PAYLOAD).status_code == 403
    assert client.post('/recruiter-access-requests', headers={'origin':'https://untrusted.example'}, json=PAYLOAD).status_code == 403
    assert client.post('/recruiter-access-requests', headers={'origin':'https://staging.example.test'}, json=PAYLOAD).status_code == 202
    assert client.get('/clients').status_code == 401
