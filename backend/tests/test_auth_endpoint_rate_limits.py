"""Offline regression contract for the remaining authentication entry points.

Proposed policy: /signup, /invitation/accept, /invitation/password and
/tester-access each get a separate five-admission/IP/60-second budget.
Both login URLs share the existing 5/IP-email and 30/IP login budgets.
Only synthetic fixtures/mocked Auth responses are used. No real signup,
invitation redemption, password update, or Supabase request occurs.
"""
from unittest.mock import AsyncMock, Mock

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient


LIMIT = 5
IP_A = "192.0.2.10"
IP_B = "192.0.2.20"
PASSWORD = "synthetic-test-password"


def assert_limited(response):
    assert response.status_code == 429
    retry = response.headers.get("Retry-After", "")
    assert retry.isdecimal()
    assert 1 <= int(retry) <= 60
    directives = {part.strip().lower() for part in
                  response.headers.get("Cache-Control", "").split(",")}
    assert "no-store" in directives


def client_at(app, ip):
    async def with_client_address(scope, receive, send):
        if scope["type"] == "http":
            scope = dict(scope, client=(ip, 12345))
        await app(scope, receive, send)
    return TestClient(with_client_address, follow_redirects=False)


def signup(client, index):
    return client.post("/signup", json={
        "email": f"signup-rate-{index}@example.com", "password": PASSWORD,
    })


def origin(staging_app):
    return {"Origin": staging_app.staging.ORIGIN}


def invited_email(staging_app):
    import os
    # This is the synthetic address set by the staging_app fixture.
    return os.environ["STAGING_INVITED_EMAILS"].split(",")[0].strip()


def accept(client, headers, index):
    return client.post("/invitation/accept", headers=headers, json={
        "token_hash": f"synthetic-invite-proof-{index:04d}-" + "x" * 30,
    })


def setup_password(client, headers, index):
    return client.post("/invitation/password", headers={
        **headers, "Authorization": f"Bearer synthetic-setup-token-{index}",
    }, json={"password": PASSWORD})


def invite_login(client, headers, email):
    return client.post("/invitation/login", headers=headers, json={
        "email": email, "password": PASSWORD,
    })


def session_login(client, email):
    return client.post("/session", json={"email": email, "password": PASSWORD})


def passcode(client, headers, value):
    return client.post("/tester-access", headers=headers, data={
        "passcode": value, "destination": "login",
    })


def open_gate(staging_app):
    response = passcode(
        staging_app.client, origin(staging_app), staging_app.staging.PASSCODE
    )
    assert response.status_code == 303


def mock_signup(cloud_app, monkeypatch):
    upstream = Mock(return_value=httpx.Response(200, json={}))
    monkeypatch.setattr(cloud_app.httpx, "post", upstream)
    return upstream


def mock_invitation(staging_app, monkeypatch):
    upstream = AsyncMock(return_value=httpx.Response(400, json={}))
    monkeypatch.setattr(staging_app.invitations, "auth", upstream)
    return upstream


def mock_session(staging_app, monkeypatch):
    upstream = Mock(side_effect=HTTPException(401, "Request declined by the service."))
    monkeypatch.setattr(staging_app.main, "cloud", upstream)
    return upstream


def test_signup_limit_blocks_new_email_before_provider(cloud_app, monkeypatch):
    upstream = mock_signup(cloud_app, monkeypatch)
    with client_at(cloud_app.app, IP_A) as client:
        for i in range(LIMIT):
            assert signup(client, i).status_code == 202
        assert_limited(signup(client, LIMIT))
    assert upstream.call_count == LIMIT


def test_signup_limit_does_not_block_independent_ip(cloud_app, monkeypatch):
    upstream = mock_signup(cloud_app, monkeypatch)
    with client_at(cloud_app.app, IP_A) as client:
        for i in range(LIMIT):
            assert signup(client, i).status_code == 202
        assert_limited(signup(client, LIMIT))
    with client_at(cloud_app.app, IP_B) as client:
        assert signup(client, LIMIT).status_code == 202
    assert upstream.call_count == LIMIT + 1


def test_signup_validation_and_login_budgets_remain_separate(cloud_app, monkeypatch):
    upstream = mock_signup(cloud_app, monkeypatch)
    login_upstream = Mock(return_value={"access_token": "synthetic-access-token"})
    monkeypatch.setattr(cloud_app, "cloud", login_upstream)
    with client_at(cloud_app.app, IP_A) as client:
        for _ in range(LIMIT):
            assert client.post("/signup", json={}).status_code == 422
        upstream.assert_not_called()
        for i in range(LIMIT):
            assert signup(client, i).status_code == 202
        assert session_login(client, "signup-rate-0@example.com").status_code == 200
    assert upstream.call_count == LIMIT
    login_upstream.assert_called_once()


def test_invitation_accept_limits_rotating_proofs(staging_app, monkeypatch):
    upstream = mock_invitation(staging_app, monkeypatch)
    for i in range(LIMIT):
        assert accept(staging_app.client, origin(staging_app), i).status_code == 410
    assert_limited(accept(staging_app.client, origin(staging_app), LIMIT))
    assert upstream.await_count == LIMIT


def test_invitation_password_limits_rotating_setup_tokens(staging_app, monkeypatch):
    upstream = mock_invitation(staging_app, monkeypatch)
    for i in range(LIMIT):
        assert setup_password(staging_app.client, origin(staging_app), i).status_code == 401
    assert_limited(setup_password(staging_app.client, origin(staging_app), LIMIT))
    assert upstream.await_count == LIMIT


def test_invitation_login_limits_before_auth(staging_app, monkeypatch):
    upstream = mock_invitation(staging_app, monkeypatch)
    email = invited_email(staging_app)
    for _ in range(LIMIT):
        assert invite_login(staging_app.client, origin(staging_app), email).status_code == 401
    assert_limited(invite_login(staging_app.client, origin(staging_app), email.upper()))
    assert upstream.await_count == LIMIT


def test_noninvited_login_attempts_are_counted_without_calling_auth(staging_app, monkeypatch):
    upstream = mock_invitation(staging_app, monkeypatch)
    email = "uninvited-rate-audit@example.com"
    for _ in range(LIMIT):
        assert invite_login(staging_app.client, origin(staging_app), email).status_code == 401
    assert_limited(invite_login(staging_app.client, origin(staging_app), email))
    upstream.assert_not_awaited()


def test_session_and_invitation_login_share_pair_budget_forward(staging_app, monkeypatch):
    open_gate(staging_app)
    session_upstream = mock_session(staging_app, monkeypatch)
    invitation_upstream = mock_invitation(staging_app, monkeypatch)
    email = invited_email(staging_app)
    for _ in range(LIMIT):
        assert session_login(staging_app.client, email).status_code == 401
    assert_limited(invite_login(staging_app.client, origin(staging_app), email.upper()))
    assert session_upstream.call_count == LIMIT
    invitation_upstream.assert_not_awaited()


def test_session_and_invitation_login_share_pair_budget_reverse(staging_app, monkeypatch):
    open_gate(staging_app)
    session_upstream = mock_session(staging_app, monkeypatch)
    invitation_upstream = mock_invitation(staging_app, monkeypatch)
    email = invited_email(staging_app)
    for _ in range(LIMIT):
        assert invite_login(staging_app.client, origin(staging_app), email).status_code == 401
    assert_limited(session_login(staging_app.client, email))
    assert invitation_upstream.await_count == LIMIT
    session_upstream.assert_not_called()


def test_session_and_invitation_login_share_ip_budget(staging_app, monkeypatch):
    open_gate(staging_app)
    session_upstream = mock_session(staging_app, monkeypatch)
    invitation_upstream = mock_invitation(staging_app, monkeypatch)
    for i in range(15):
        assert session_login(staging_app.client, f"session-rate-{i}@example.com").status_code == 401
        assert invite_login(staging_app.client, origin(staging_app),
                            f"uninvited-rate-{i}@example.com").status_code == 401
    assert_limited(session_login(staging_app.client, "new-session-rate@example.com"))
    assert_limited(invite_login(staging_app.client, origin(staging_app),
                                "new-uninvited-rate@example.com"))
    assert session_upstream.call_count == 15
    invitation_upstream.assert_not_awaited()


def test_staging_passcode_limit_does_not_issue_gate_cookie(staging_app):
    for _ in range(LIMIT):
        assert passcode(staging_app.client, origin(staging_app),
                        "synthetic-incorrect-passcode").status_code == 401
    response = passcode(staging_app.client, origin(staging_app), staging_app.staging.PASSCODE)
    assert_limited(response)
    assert "set-cookie" not in response.headers
    assert staging_app.client.get("/workspace").status_code == 303


def test_invalid_origin_does_not_consume_invitation_quota(staging_app, monkeypatch):
    upstream = mock_invitation(staging_app, monkeypatch)
    for i in range(LIMIT + 1):
        assert accept(staging_app.client, {"Origin": "https://wrong.example.test"},
                      i).status_code == 403
    upstream.assert_not_awaited()
    assert accept(staging_app.client, origin(staging_app), 99).status_code == 410
    upstream.assert_awaited_once()


def test_invitation_accept_password_passcode_logout_health_use_separate_budgets(
    staging_app, monkeypatch
):
    upstream = mock_invitation(staging_app, monkeypatch)
    for i in range(LIMIT):
        assert accept(staging_app.client, origin(staging_app), i).status_code == 410
    assert setup_password(staging_app.client, origin(staging_app), 1).status_code == 401
    assert upstream.await_count == LIMIT + 1
    open_gate(staging_app)
    response = staging_app.client.post("/invitation/logout",
                                       headers=origin(staging_app), json={})
    assert response.status_code == 200
    assert staging_app.client.get("/health").status_code == 200


def test_bad_origin_and_wrong_format_do_not_consume_passcode_quota(staging_app):
    for _ in range(LIMIT + 1):
        assert passcode(staging_app.client, {"Origin": "https://wrong.example.test"},
                        "wrong").status_code == 403
        assert staging_app.client.post("/tester-access", headers=origin(staging_app),
                                       json={"passcode": "wrong"}).status_code == 415
    open_gate(staging_app)
