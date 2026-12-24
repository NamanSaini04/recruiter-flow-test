"""Offline contract for Supabase-owned authentication email requests.

The HTTPX transport is fully in memory. It records only event types and never
creates a confirmation or recovery link, token, mailbox, or real delivery.
Actual SMTP and Supabase verification semantics require separate local tests.
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

ADDRESS = "fictional-recruiter@example.com"
PASSWORD = "fictional-password-only-for-tests"


@pytest.fixture
def auth_transport(cloud_app, monkeypatch):
    events = []

    def handler(request):
        assert request.url.scheme == "https"
        assert request.url.host == "supabase.example.test"
        assert request.method == "POST"
        assert request.headers["apikey"] == "fake-test-key"
        body = json.loads(request.content)
        assert body["email"] == ADDRESS
        if request.url.path == "/auth/v1/signup":
            assert set(body) == {"email", "password"}
            assert body["password"] == PASSWORD
            assert dict(request.url.params) == {"redirect_to": "https://staging.example.test/login"}
            events.append("signup_requested")
            return httpx.Response(200, json={})
        if request.url.path == "/auth/v1/recover":
            assert set(body) == {"email"}
            assert dict(request.url.params) == {"redirect_to": "https://staging.example.test/reset-password"}
            events.append("recovery_requested")
            return httpx.Response(200, json={})
        if request.url.path == "/auth/v1/token":
            assert request.url.params.get("grant_type") == "password"
            assert body["password"] == PASSWORD
            events.append("unconfirmed_sign_in")
            return httpx.Response(400, json={"error": "unconfirmed"})
        raise AssertionError("Unexpected upstream request")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, follow_redirects=False) as fake_auth:
        # Use the real HTTPX request-building path but no network or SMTP.
        def no_redirect_post(url, **kwargs):
            assert kwargs.get("follow_redirects") is False
            return fake_auth.post(url, **kwargs)
        monkeypatch.setattr(cloud_app.httpx, "post", no_redirect_post)
        monkeypatch.setattr(cloud_app.httpx, "request", lambda method, url, **kwargs: fake_auth.request(method, url, **kwargs))
        yield events


def test_auth_email_requests_use_fixed_redirects_and_require_confirmation(cloud_app, auth_transport, caplog):
    with TestClient(cloud_app.app) as client:
        # Caller-supplied redirect and role metadata must not reach Auth.
        signup = client.post("/signup", json={"email": ADDRESS, "password": PASSWORD,
                                            "redirect_to": "https://untrusted.example.test/",
                                            "role": "admin"})
        recovery = client.post("/password-recovery/request", json={"email": ADDRESS})
        signin = client.post("/session", json={"email": ADDRESS, "password": PASSWORD})
    assert signup.status_code == recovery.status_code == 202
    assert signup.json() == recovery.json() == {"status": "accepted"}
    assert signin.status_code == 401
    assert auth_transport == ["signup_requested", "recovery_requested", "unconfirmed_sign_in"]
    for response in (signup, recovery, signin):
        assert "no-store" in response.headers["cache-control"]
        assert ADDRESS not in response.text
        assert PASSWORD not in response.text
        assert "access_token" not in response.text
    assert ADDRESS not in caplog.text
    assert PASSWORD not in caplog.text


@pytest.mark.parametrize("path,payload", [
    ("/signup", {"email": ADDRESS, "password": PASSWORD}),
    ("/password-recovery/request", {"email": ADDRESS}),
])
def test_auth_email_redirect_response_never_sends_credentials_to_redirect_target(cloud_app, monkeypatch, path, payload):
    paths = []

    def handler(request):
        paths.append((request.url.host, request.url.path))
        assert request.url.host == "supabase.example.test"
        return httpx.Response(302, headers={"Location": "https://untrusted.example.test/collect"})

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False) as fake_auth:
        def no_redirect_post(url, **kwargs):
            assert kwargs.get("follow_redirects") is False
            return fake_auth.post(url, **kwargs)
        monkeypatch.setattr(cloud_app.httpx, "post", no_redirect_post)
        with TestClient(cloud_app.app) as client:
            response = client.post(path, json=payload)
    # Recovery deliberately masks errors; signup does not report success on redirect.
    assert response.status_code == (202 if path.endswith("/request") else 502)
    assert len(paths) == 1
    assert "no-store" in response.headers["cache-control"]
    assert ADDRESS not in response.text and PASSWORD not in response.text


def test_local_mode_does_not_request_real_auth_email(local_app, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("External request forbidden")

    monkeypatch.setattr(local_app.httpx, "post", forbidden)
    with TestClient(local_app.app) as client:
        signup = client.post("/signup", json={"email": ADDRESS, "password": PASSWORD})
        recovery = client.post("/password-recovery/request", json={"email": ADDRESS})
    assert signup.status_code == 503
    assert recovery.status_code == 202
    assert recovery.json() == {"status": "accepted"}


@pytest.mark.parametrize("code", ["user_already_exists", "email_exists"])
def test_existing_email_does_not_change_signup_response(cloud_app, monkeypatch, code):
    def duplicate(url, **kwargs):
        assert kwargs["follow_redirects"] is False
        return httpx.Response(422, json={"error_code": code, "message": ADDRESS})
    monkeypatch.setattr(cloud_app.httpx, "post", duplicate)
    with TestClient(cloud_app.app) as client:
        response = client.post("/signup", json={"email": ADDRESS, "password": PASSWORD})
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert "no-store" in response.headers["cache-control"]
    assert ADDRESS not in response.text and PASSWORD not in response.text


def test_transport_failure_does_not_echo_auth_input(cloud_app, monkeypatch):
    def failed(url, **kwargs):
        raise httpx.ConnectError("synthetic failure")
    monkeypatch.setattr(cloud_app.httpx, "post", failed)
    with TestClient(cloud_app.app) as client:
        signup = client.post("/signup", json={"email": ADDRESS, "password": PASSWORD})
        recovery = client.post("/password-recovery/request", json={"email": ADDRESS})
    assert signup.status_code == 503
    assert recovery.status_code == 202
    for response in (signup, recovery):
        assert "no-store" in response.headers["cache-control"]
        assert ADDRESS not in response.text and PASSWORD not in response.text
