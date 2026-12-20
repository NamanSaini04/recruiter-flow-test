"""Real staging gate and invitation routes with a mocked Supabase service."""
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import ORIGIN, INVITED, PASSCODE

PROOF = "fake-invite-token-" + "x" * 30
USER = {"email": INVITED, "email_confirmed_at": "2026-12-01T00:00:00Z"}
ORIGIN_HEADER = {"Origin": ORIGIN}


def test_public_landing_and_health(staging_app):
    client = staging_app.client
    assert client.get("/").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_protected_route_without_cookie(staging_app):
    assert staging_app.client.get("/clients").status_code == 401
    response = staging_app.client.get("/workspace")
    assert response.status_code == 303
    assert response.headers["location"] == "/login?expired=1"


def test_staging_expired_blocks_workspace_but_not_health(staging_app, monkeypatch):
    monkeypatch.setattr(staging_app.staging, "EXPIRES", int(time.time()) - 1)
    assert staging_app.client.get("/workspace").status_code == 403
    assert staging_app.client.get("/health").status_code == 200


def test_wrong_origin_rejects_invitation(staging_app):
    r = staging_app.client.post("/invitation/accept", json={"token_hash": PROOF},
                               headers={"Origin": "https://not-allowed.example.test"})
    assert r.status_code == 403


def test_malformed_invitation(staging_app):
    r = staging_app.client.post("/invitation/accept", json={"token_hash": "short"}, headers=ORIGIN_HEADER)
    assert r.status_code == 422


@pytest.mark.parametrize("status", [400, 401])
def test_rejected_invitation_returns_410(staging_app, monkeypatch, status):
    auth = AsyncMock(return_value=httpx.Response(status, json={}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    assert staging_app.client.post("/invitation/accept", headers=ORIGIN_HEADER,
                                   json={"token_hash": PROOF}).status_code == 410


@pytest.mark.parametrize("user", [
    {"email": "not-invited@example.test", "email_confirmed_at": "2026-12-01"},
    {"email": INVITED, "email_confirmed_at": None},
])
def test_verified_invite_still_requires_eligibility(staging_app, monkeypatch, user):
    auth = AsyncMock(return_value=httpx.Response(200, json={"user": user, "access_token": "fake-setup-token"}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    r = staging_app.client.post("/invitation/accept", headers=ORIGIN_HEADER, json={"token_hash": PROOF})
    assert r.status_code == 403


def test_valid_invite_returns_setup_token(staging_app, monkeypatch):
    auth = AsyncMock(return_value=httpx.Response(200, json={"user": USER, "access_token": "fake-setup-token"}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    r = staging_app.client.post("/invitation/accept", headers=ORIGIN_HEADER, json={"token_hash": PROOF})
    assert r.status_code == 200
    assert r.json() == {"setup_token": "fake-setup-token", "email": INVITED}
    auth.assert_awaited_once_with("POST", "verify", payload={"type": "invite", "token_hash": PROOF})


def test_password_setup_requires_token(staging_app):
    r = staging_app.client.post("/invitation/password", headers=ORIGIN_HEADER, json={"password": "test-password15"})
    assert r.status_code == 401


def test_short_password_rejected(staging_app):
    r = staging_app.client.post("/invitation/password", headers={**ORIGIN_HEADER, "Authorization": "Bearer test-token"},
                               json={"password": "short"})
    assert r.status_code == 422


def test_password_setup_sets_cookie(staging_app, monkeypatch):
    auth = AsyncMock(side_effect=[httpx.Response(200, json=USER), httpx.Response(200, json=USER)])
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    r = staging_app.client.post("/invitation/password",
                               headers={**ORIGIN_HEADER, "Authorization": "Bearer fake-setup-token"},
                               json={"password": "test-password15"})
    assert r.status_code == 200
    assert r.json() == {"email": INVITED}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert staging_app.client.get("/workspace").status_code == 200
    assert staging_app.client.get("/clients").status_code == 401  # gate alone is not identity


def test_login_bad_credentials(staging_app, monkeypatch):
    auth = AsyncMock(return_value=httpx.Response(400, json={}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    r = staging_app.client.post("/invitation/login", headers=ORIGIN_HEADER,
                               json={"email": INVITED, "password": "incorrect"})
    assert r.status_code == 401
    assert "access_token" not in r.json()


def test_nonallowlisted_login_does_not_call_auth(staging_app, monkeypatch):
    auth = AsyncMock()
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    r = staging_app.client.post("/invitation/login", headers=ORIGIN_HEADER,
                               json={"email": "uninvited@example.test", "password": "test-password"})
    assert r.status_code == 401
    auth.assert_not_awaited()


def test_login_and_signout_clear_gate(staging_app, monkeypatch):
    auth = AsyncMock(return_value=httpx.Response(200, json={"user": USER, "access_token": "fake-access-token"}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    client = staging_app.client
    r = client.post("/invitation/login", headers=ORIGIN_HEADER, json={"email": INVITED, "password": "test-password"})
    assert r.status_code == 200
    assert r.json()["access_token"] == "fake-access-token"
    assert client.get("/workspace").status_code == 200
    out = client.post("/invitation/logout", headers=ORIGIN_HEADER, json={})
    assert out.status_code == 200
    assert out.json() == {"signed_out": True}
    assert client.get("/workspace").status_code == 303


def test_passcode_rejects_incorrect_value(staging_app):
    r = staging_app.client.post("/tester-access", headers=ORIGIN_HEADER,
                               data={"passcode": "wrong", "destination": "login"})
    assert r.status_code == 401


def test_valid_passcode_opens_gate(staging_app):
    r = staging_app.client.post("/tester-access", headers=ORIGIN_HEADER,
                               data={"passcode": PASSCODE, "destination": "login"})
    assert r.status_code == 303
    assert r.headers["location"] == "/login?access=passcode"
    assert staging_app.client.get("/workspace").status_code == 200


def test_invitation_rejects_14_character_password(staging_app):
    r = staging_app.client.post(
        "/invitation/password",
        headers=ORIGIN_HEADER,
        json={"password": "x" * 14},
    )
    assert r.status_code == 422
