"""Offline regression tests for scoped Supabase logout.

Uses the existing cloud_app fixture. Every Auth request is mocked.
The synthetic JWT is not a real Supabase credential.
"""
from unittest.mock import Mock
from uuid import UUID

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

OWNER = "0a9c9000-0000-4000-8000-000000000001"
SESSION = "0a9c9000-0000-4000-8000-000000000002"
OTHER = "0a9c9000-0000-4000-8000-000000000003"
LOGOUT = "/logout"


def synthetic_token(claims=None):
    payload = {"sub": OWNER, "session_id": SESSION} if claims is None else claims
    return jwt.encode(payload, "offline-logout-test-signing-key-12345", algorithm="HS256")


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def assert_auth_lookup(request, token):
    assert request.args[0:2] == (
        "GET", "https://supabase.example.test/auth/v1/user"
    )
    assert request.kwargs["headers"]["Authorization"] == headers(token)["Authorization"]


def assert_scoped_logout(request, token):
    assert request.args[0:2] == (
        "POST", "https://supabase.example.test/auth/v1/logout?scope=local"
    )
    assert request.kwargs["headers"]["Authorization"] == headers(token)["Authorization"]
    assert request.kwargs["headers"]["apikey"] == "fake-test-key"


@pytest.mark.parametrize("request_headers", [
    pytest.param({}, id="missing-token"),
    pytest.param({"Authorization": "Basic invalid"}, id="wrong-scheme"),
])
def test_logout_requires_bearer(cloud_app, monkeypatch, request_headers):
    upstream = Mock(side_effect=AssertionError("Auth request should not be made"))
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post(LOGOUT, headers=request_headers)
    assert response.status_code == 401
    upstream.assert_not_called()


def test_logout_rejects_invalid_identity(cloud_app, monkeypatch):
    token = "invalid-token"
    upstream = Mock(return_value=httpx.Response(401, json={}))
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post(LOGOUT, headers=headers(token))
    assert response.status_code == 401
    upstream.assert_called_once()
    assert_auth_lookup(upstream.call_args, token)


def test_logout_uses_verified_token_and_current_session_scope(cloud_app, monkeypatch):
    token = synthetic_token()
    upstream = Mock(side_effect=[
        httpx.Response(200, json={"id": OWNER}),
        httpx.Response(204),
    ])
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        # Even if a caller asks for global scope, the server only sends local scope.
        response = client.post(LOGOUT, headers=headers(token), json={"scope": "global"})
    assert response.status_code == 200
    assert response.json()["signed_out"] is True
    assert upstream.call_count == 2
    assert_auth_lookup(upstream.call_args_list[0], token)
    assert_scoped_logout(upstream.call_args_list[1], token)


@pytest.mark.parametrize("token", [
    pytest.param(synthetic_token({"sub": OWNER}), id="missing-session-id"),
    pytest.param(synthetic_token({"sub": OWNER, "session_id": "bad"}), id="malformed-session-id"),
    pytest.param(synthetic_token({"sub": OWNER, "session_id": str(UUID(int=0))}), id="zero-session-id"),
    pytest.param(synthetic_token({"sub": OTHER, "session_id": SESSION}), id="subject-does-not-match"),
    pytest.param("not-a-jwt", id="unparseable-token"),
])
def test_logout_refuses_unsafe_session_scope(cloud_app, monkeypatch, token):
    # Mock an upstream success to ensure the local check is still performed.
    upstream = Mock(return_value=httpx.Response(200, json={"id": OWNER}))
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post(LOGOUT, headers=headers(token))
    assert response.status_code == 401
    upstream.assert_called_once()
    assert_auth_lookup(upstream.call_args, token)


@pytest.mark.parametrize(("upstream_status", "expected"), [
    (400, 401), (401, 401), (403, 401), (429, 429),
    (500, 502), (200, 502),
])
def test_logout_handles_provider_errors(cloud_app, monkeypatch, upstream_status, expected):
    token = synthetic_token()
    upstream = Mock(side_effect=[
        httpx.Response(200, json={"id": OWNER}),
        httpx.Response(upstream_status, json={"detail": "private upstream error"}),
    ])
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post(LOGOUT, headers=headers(token))
    assert response.status_code == expected
    assert response.json().get("signed_out") is not True
    assert "private upstream error" not in response.text
    assert upstream.call_count == 2
    assert_auth_lookup(upstream.call_args_list[0], token)
    assert_scoped_logout(upstream.call_args_list[1], token)


def test_logout_timeout_is_controlled(cloud_app, monkeypatch):
    token = synthetic_token()
    upstream = Mock(side_effect=[
        httpx.Response(200, json={"id": OWNER}),
        httpx.ReadTimeout("simulated outage"),
    ])
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post(LOGOUT, headers=headers(token))
    assert response.status_code == 503
    assert response.json().get("signed_out") is not True
    assert upstream.call_count == 2
    assert_auth_lookup(upstream.call_args_list[0], token)
    assert_scoped_logout(upstream.call_args_list[1], token)
