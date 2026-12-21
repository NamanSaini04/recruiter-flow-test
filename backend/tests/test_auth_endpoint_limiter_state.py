"""Deterministic recovery tests for all remaining authentication gates."""
from unittest.mock import Mock, AsyncMock

import httpx
from fastapi import HTTPException

from test_auth_endpoint_rate_limits import (
    signup, passcode, open_gate, origin, invite_login, session_login,
    invited_email, accept, setup_password, assert_limited,
)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_signup_recovers_after_window(cloud_app, monkeypatch):
    from fastapi.testclient import TestClient
    clock = Clock()
    monkeypatch.setitem(cloud_app._auth_action_rate_limiters, "signup",
                        cloud_app._AuthActionRateLimiter(clock=clock))
    upstream = Mock(return_value=httpx.Response(200, json={}))
    monkeypatch.setattr(cloud_app.httpx, "post", upstream)
    with TestClient(cloud_app.app) as client:
        for i in range(5):
            assert signup(client, i).status_code == 202
        assert_limited(signup(client, 5))
        assert upstream.call_count == 5
        clock.now = 60
        assert signup(client, 6).status_code == 202
        assert upstream.call_count == 6


def test_staging_passcode_recovers_after_window(staging_app, monkeypatch):
    clock = Clock()
    module = staging_app.main
    monkeypatch.setitem(module._auth_action_rate_limiters, "tester_access",
                        module._AuthActionRateLimiter(clock=clock))
    for _ in range(5):
        assert passcode(staging_app.client, origin(staging_app), "wrong").status_code == 401
    response = passcode(staging_app.client, origin(staging_app), staging_app.staging.PASSCODE)
    assert_limited(response)
    assert "set-cookie" not in response.headers
    clock.now = 60
    open_gate(staging_app)
    assert staging_app.client.get("/workspace").status_code == 200


def test_shared_login_budget_recovers_for_both_routes(staging_app, monkeypatch):
    clock = Clock()
    module = staging_app.main
    monkeypatch.setattr(module, "_login_rate_limiter", module._LoginRateLimiter(clock=clock))
    auth = AsyncMock(return_value=httpx.Response(400, json={}))
    monkeypatch.setattr(staging_app.invitations, "auth", auth)
    upstream = Mock(side_effect=HTTPException(401, "Request declined by the service."))
    monkeypatch.setattr(module, "cloud", upstream)
    open_gate(staging_app)
    email = invited_email(staging_app)
    for _ in range(5):
        assert invite_login(staging_app.client, origin(staging_app), email).status_code == 401
    assert_limited(session_login(staging_app.client, email))
    assert_limited(invite_login(staging_app.client, origin(staging_app), email))
    assert auth.await_count == 5
    upstream.assert_not_called()
    clock.now = 60
    assert session_login(staging_app.client, email).status_code == 401
    assert invite_login(staging_app.client, origin(staging_app), email).status_code == 401
    assert upstream.call_count == 1
    assert auth.await_count == 6


def test_invitation_accept_and_password_budgets_expire_independently(
    staging_app, monkeypatch
):
    main = staging_app.main
    accept_clock, password_clock = Clock(), Clock()
    for action, clock in (("invitation_accept", accept_clock),
                          ("invitation_password", password_clock)):
        monkeypatch.setitem(main._auth_action_rate_limiters, action,
                            main._AuthActionRateLimiter(clock=clock))
    upstream = AsyncMock(return_value=httpx.Response(400, json={}))
    monkeypatch.setattr(staging_app.invitations, "auth", upstream)
    for i in range(5):
        assert accept(staging_app.client, origin(staging_app), i).status_code == 410
        assert setup_password(staging_app.client, origin(staging_app), i).status_code == 401
    assert_limited(accept(staging_app.client, origin(staging_app), 5))
    assert_limited(setup_password(staging_app.client, origin(staging_app), 5))
    assert upstream.await_count == 10
    accept_clock.now = 60
    assert accept(staging_app.client, origin(staging_app), 6).status_code == 410
    assert_limited(setup_password(staging_app.client, origin(staging_app), 6))
    password_clock.now = 60
    assert setup_password(staging_app.client, origin(staging_app), 7).status_code == 401
    assert upstream.await_count == 12
