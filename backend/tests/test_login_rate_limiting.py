"""Offline regression contract for POST /session abuse protection.

Proposed local policy: 5 attempts per IP/email pair and 30 per IP
in a rolling 60-second window. Count validly formed attempts, including
successful logins, before calling the identity provider.

The client addresses are synthetic. No actual Supabase requests are made.
"""
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


IP_A = "192.0.2.10"
IP_B = "192.0.2.20"
EMAIL = "rate-audit@example.com"
OTHER_EMAIL = "other-rate-audit@example.com"
PASSWORD = "synthetic-test-password"
PAIR_LIMIT = 5
IP_LIMIT = 30
WINDOW_SECONDS = 60


def client_at(app, ip):
    """Supply an ASGI client address without trusting HTTP headers."""
    async def with_client_address(scope, receive, send):
        if scope["type"] == "http":
            scope = dict(scope, client=(ip, 12345))
        await app(scope, receive, send)

    return TestClient(with_client_address)


def login(client, email=EMAIL, password=PASSWORD, **kwargs):
    return client.post(
        "/session",
        json={"email": email, "password": password},
        **kwargs,
    )


def reject_login(*args, **kwargs):
    raise HTTPException(401, "Request declined by the service.")


@pytest.fixture
def rejected_auth(cloud_app, monkeypatch):
    upstream = Mock(side_effect=reject_login)
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    return upstream


def assert_limited(response):
    assert response.status_code == 429
    retry = response.headers.get("Retry-After")
    assert retry is not None, "429 response must include Retry-After"
    assert retry.isdecimal(), "Retry-After must be whole seconds"
    assert 1 <= int(retry) <= WINDOW_SECONDS


def exhaust_pair(client, email=EMAIL):
    for _ in range(PAIR_LIMIT):
        assert login(client, email=email).status_code == 401


def test_first_cloud_login_failure_is_preserved(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        assert login(client).status_code == 401
    rejected_auth.assert_called_once()


def test_first_cloud_login_success_is_preserved(cloud_app, monkeypatch):
    upstream = Mock(return_value={"access_token": "synthetic-access-token"})
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    with client_at(cloud_app.app, IP_A) as client:
        response = login(client)
    assert response.status_code == 200
    assert response.json()["access_token"] == "synthetic-access-token"
    upstream.assert_called_once()


def test_sixth_attempt_blocked_before_cloud_auth(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(login(client))
    assert rejected_auth.call_count == PAIR_LIMIT


def test_email_case_cannot_reset_pair_limit(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(login(client, email=EMAIL.upper()))
    assert rejected_auth.call_count == PAIR_LIMIT


def test_forwarding_headers_cannot_reset_pair_limit(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(login(client, headers={
            "X-Forwarded-For": IP_B,
            "X-Real-IP": IP_B,
            "Forwarded": f"for={IP_B}",
        }))
    assert rejected_auth.call_count == PAIR_LIMIT


def test_pair_limit_does_not_block_other_email(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(login(client))
        assert login(client, email=OTHER_EMAIL).status_code == 401
    assert rejected_auth.call_count == PAIR_LIMIT + 1


def test_pair_limit_does_not_block_independent_ip(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(login(client))
    with client_at(cloud_app.app, IP_B) as client:
        assert login(client).status_code == 401
    assert rejected_auth.call_count == PAIR_LIMIT + 1


def test_ip_limit_blocks_rotation_between_email_addresses(
    cloud_app, rejected_auth
):
    with client_at(cloud_app.app, IP_A) as client:
        for attempt in range(IP_LIMIT):
            assert login(client, email=f"rate-{attempt}@example.com").status_code == 401
        assert_limited(login(client, email="new-rate-audit@example.com"))
    assert rejected_auth.call_count == IP_LIMIT
    with client_at(cloud_app.app, IP_B) as client:
        assert login(client, email="new-rate-audit@example.com").status_code == 401
    assert rejected_auth.call_count == IP_LIMIT + 1


def test_successful_attempts_also_consume_budget(cloud_app, monkeypatch):
    upstream = Mock(return_value={"access_token": "synthetic-access-token"})
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    with client_at(cloud_app.app, IP_A) as client:
        for _ in range(PAIR_LIMIT):
            assert login(client).status_code == 200
        assert_limited(login(client))
    assert upstream.call_count == PAIR_LIMIT


def test_health_is_not_throttled_by_login_attempts(cloud_app, rejected_auth):
    with client_at(cloud_app.app, IP_A) as client:
        exhaust_pair(client)
        assert client.get("/health").status_code == 200


def test_local_demo_has_same_login_protection(local_app):
    with client_at(local_app.app, IP_A) as client:
        exhaust_pair(client, email="demo@example.test")
        assert_limited(login(
            client,
            email="demo@example.test",
            password=local_app.PASSWORD,
        ))
    with client_at(local_app.app, IP_B) as client:
        assert login(
            client,
            email="demo@example.test",
            password=local_app.PASSWORD,
        ).status_code == 200
