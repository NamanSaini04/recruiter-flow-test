"""Offline checks for Swagger's recruiter JWT and candidate capability schemes."""

import hashlib
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from conftest import ORIGIN, PASSCODE


@pytest.fixture
def api(cloud_app):
    with TestClient(cloud_app.app) as client:
        yield client, cloud_app


def test_openapi_distinguishes_signed_recruiter_from_candidate_capability(api):
    client, _ = api
    schema_response = client.get('/openapi.json')
    assert schema_response.status_code == 200
    schema = schema_response.json()
    schemes = schema['components']['securitySchemes']
    assert schemes['RecruiterJWT']['type'] == 'http'
    assert schemes['RecruiterJWT']['scheme'] == 'bearer'
    assert schemes['RecruiterJWT']['bearerFormat'] == 'JWT'
    assert schemes['PsychometricCapability']['type'] == 'http'
    assert schemes['PsychometricCapability']['scheme'] == 'bearer'
    assert schema['paths']['/clients']['get']['security'] == [{'RecruiterJWT': []}]
    assert schema['paths']['/clients']['post']['security'] == [{'RecruiterJWT': []}]
    for path in ('/psychometric/candidate/view', '/psychometric/candidate/submit'):
        assert schema['paths'][path]['post']['security'] == [{'PsychometricCapability': []}]
    for path, method in (('/health', 'get'), ('/session', 'post')):
        assert 'security' not in schema['paths'][path][method]
    assert 'no-store' in schema_response.headers['cache-control']


def test_swagger_does_not_persist_authorization(api):
    client, _ = api
    response = client.get('/docs')
    assert response.status_code == 200
    assert 'http://' not in response.text and 'https://' not in response.text
    assert 'Ask your administrator to check the local documentation assets.' in response.text
    assert re.findall(r'<script[^>]*src="([^"]+)"', response.text) == [
        './_docs/swagger-ui-bundle.js', './_docs/initializer.js']
    assert '<script>' not in response.text
    csp = response.headers['content-security-policy']
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp
    assert "script-src 'self' 'unsafe-inline'" not in csp
    initializer = client.get('/_docs/initializer.js')
    assert initializer.status_code == 200
    assert 'persistAuthorization: false' in initializer.text
    assert 'validatorUrl: null' in initializer.text
    assert 'oauth2RedirectUrl: null' in initializer.text
    assert 'queryConfigEnabled: false' in initializer.text
    assert 'no-store' in initializer.headers['cache-control']
    assert 'no-store' in response.headers['cache-control']


@pytest.mark.parametrize('asset,digest', [
    ('swagger-ui-bundle.js', '0d4f20c3e71a767d7a059688b246a6ec087ea143b807281cfefd3dd50ae72637'),
    ('swagger-ui.css', '9e576f8322132c76949da47f9bb53c891373c303ea3a761ff548ffc9de50a98c'),
    ('favicon-32x32.png', '3ed612f41e050ca5e7000cad6f1cbe7e7da39f65fca99c02e99e6591056e5837'),
])
def test_pinned_swagger_assets_are_local_and_not_cached(api, asset, digest):
    client, _ = api
    response = client.get('/_docs/' + asset)
    assert response.status_code == 200
    assert hashlib.sha256(response.content).hexdigest() == digest
    assert 'no-store' in response.headers['cache-control']


def test_documentation_only_exposes_allowlisted_assets(api):
    client, _ = api
    assert client.get('/_docs/README.md').status_code == 404
    assert client.get('/_docs/LICENSE').status_code == 404
    assert client.get('/_docs/%2e%2e/main.py').status_code == 404
    assert client.get('/docs/oauth2-redirect').status_code == 404
    redoc = client.get('/redoc', follow_redirects=False)
    assert redoc.status_code == 307 and redoc.headers['location'] == './docs'


@pytest.mark.parametrize('name,digest', [
    ('LICENSE', 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'),
    ('NOTICE', '0d20d1adef18aee3f40dd258172155521ce702ac445cb5f7b7d60ed32dad2fb2'),
    ('swagger-ui-bundle.js.LICENSE.txt', '36d79f6c047e37b972f87e93ea4c9078c55dfdc9de1ce2ebf3c668976480699c'),
])
def test_vendored_swagger_license_is_included(name, digest):
    asset = Path(__file__).resolve().parents[1] / 'swagger_ui' / name
    assert hashlib.sha256(asset.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize('authorization', [None, 'Basic fictional', 'Bearer invalid-token'])
def test_swagger_scheme_does_not_bypass_runtime_auth(api, monkeypatch, authorization):
    client, app = api
    calls = []

    def fake_cloud(method, path, token=None, **kwargs):
        calls.append((method, path, token))
        if path == '/auth/v1/user':
            raise HTTPException(401, 'Session expired or invalid.')
        raise AssertionError('A denied user must not reach candidate data')

    monkeypatch.setattr(app, 'cloud', fake_cloud)
    headers = {'Authorization': authorization} if authorization else {}
    response = client.get('/clients', headers=headers)
    assert response.status_code == 401
    assert all(path == '/auth/v1/user' for _, path, _ in calls)


def test_recruiter_bearer_is_forwarded_through_existing_identity_check(api, monkeypatch):
    client, app = api
    calls = []

    def fake_cloud(method, path, token=None, **kwargs):
        calls.append((method, path, token))
        if path == '/auth/v1/user':
            return {'id': '00000000-0000-4000-8000-000000000001'}
        if path == '/rest/v1/talent_clients':
            return []
        raise AssertionError('Unexpected upstream request')

    monkeypatch.setattr(app, 'cloud', fake_cloud)
    response = client.get('/clients', headers={'Authorization': 'Bearer fictional-recruiter-jwt'})
    assert response.status_code == 200
    assert calls == [('GET', '/auth/v1/user', 'fictional-recruiter-jwt'),
                     ('GET', '/rest/v1/talent_clients', 'fictional-recruiter-jwt')]


def test_staging_tester_gate_remains_separate_from_recruiter_jwt(staging_app):
    client = staging_app.client
    assert client.get('/docs').status_code == 401
    assert client.get('/openapi.json').status_code == 401
    assert client.get('/_docs/swagger-ui-bundle.js').status_code == 401
    assert client.get('/redoc', follow_redirects=False).status_code == 401
    unlock = client.post('/tester-access', data={'passcode': PASSCODE, 'destination': 'login'},
                         headers={'Origin': ORIGIN})
    assert unlock.status_code == 303
    documentation = client.get('/docs')
    assert documentation.status_code == 200
    assert "script-src 'self'" in documentation.headers['content-security-policy']
    assert client.get('/_docs/swagger-ui-bundle.js').status_code == 200
    assert client.get('/openapi.json').status_code == 200
    # A tester pass only exposes documentation; it is never recruiter identity.
    assert client.get('/clients').status_code == 401


def test_prefixed_staging_documentation_keeps_gate_and_strict_csp(staging_app):
    # Simulate a reverse proxy mounting the same app under an ASGI root_path.
    with TestClient(staging_app.staging.app, base_url=ORIGIN, root_path='/prefix',
                    follow_redirects=False) as client:
        for path in ('/prefix/docs', '/prefix/openapi.json',
                     '/prefix/_docs/swagger-ui-bundle.js', '/prefix/_docs/initializer.js'):
            assert client.get(path).status_code == 401

        unlock = staging_app.client.post('/tester-access',
            data={'passcode': PASSCODE, 'destination': 'login'}, headers={'Origin': ORIGIN})
        assert unlock.status_code == 303
        client.cookies.update(staging_app.client.cookies)

        docs = client.get('/prefix/docs')
        assert docs.status_code == 200
        assert docs.headers['content-security-policy'] == staging_app.main.SWAGGER_CSP
        assert "script-src 'self'" in docs.headers['content-security-policy']
        assert "connect-src 'self'" in docs.headers['content-security-policy']
        assert 'no-store' in docs.headers['cache-control']
        for path in ('/prefix/openapi.json', '/prefix/_docs/swagger-ui-bundle.js',
                     '/prefix/_docs/swagger-ui.css', '/prefix/_docs/initializer.js'):
            assert client.get(path).status_code == 200
        redoc = client.get('/prefix/redoc')
        assert redoc.status_code == 307 and redoc.headers['location'] == './docs'
        # The relative HTML and initializer URLs must remain below the prefix.
        document_url = ORIGIN + '/prefix/docs'
        assert urljoin(document_url, './_docs/swagger-ui-bundle.js') == ORIGIN + '/prefix/_docs/swagger-ui-bundle.js'
        assert urljoin(document_url, './openapi.json') == ORIGIN + '/prefix/openapi.json'
        assert urljoin(ORIGIN + '/prefix/redoc', redoc.headers['location']) == document_url


def test_local_jwt_signin_authorize_and_logout(client):
    """A token suitable for Swagger still obeys the real local session checks."""
    login = client.post('/session', json={'email': 'demo@example.test', 'password': 'local-test-password'})
    assert login.status_code == 200
    token = login.json()['access_token']
    headers = {'Authorization': f'Bearer {token}'}
    assert client.get('/clients', headers=headers).status_code == 200
    assert client.post('/logout', headers=headers).status_code == 200
    assert client.get('/clients', headers=headers).status_code == 401
