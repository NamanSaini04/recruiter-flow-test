"""Deterministic login limiter tests. No network calls or real-time sleeps."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from fastapi import HTTPException
from fastapi.testclient import TestClient


IP_A = "192.0.2.10"
IP_B = "192.0.2.20"
IP_C = "192.0.2.30"
EMAIL = "state-audit@example.com"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_window_boundary_and_rejected_requests_do_not_extend_it(cloud_app):
    clock = Clock()
    limiter = cloud_app._LoginRateLimiter(clock=clock)
    assert [limiter.retry_after(IP_A, EMAIL) for _ in range(5)] == [0] * 5
    assert limiter.retry_after(IP_A, EMAIL) == 60
    clock.now = 59.9
    assert limiter.retry_after(IP_A, EMAIL) == 1
    clock.now = 60.0
    assert limiter.retry_after(IP_A, EMAIL) == 0


def test_rolling_window_releases_attempts_individually(cloud_app):
    clock = Clock()
    limiter = cloud_app._LoginRateLimiter(clock=clock)
    for second in (0, 10, 20, 30, 40):
        clock.now = second
        assert limiter.retry_after(IP_A, EMAIL) == 0
    clock.now = 50
    assert limiter.retry_after(IP_A, EMAIL) == 10
    clock.now = 60
    assert limiter.retry_after(IP_A, EMAIL) == 0
    clock.now = 61
    assert limiter.retry_after(IP_A, EMAIL) == 9
    clock.now = 70
    assert limiter.retry_after(IP_A, EMAIL) == 0


def test_capacity_preserves_live_buckets_and_reclaims_idle_ones(cloud_app):
    clock = Clock()
    limiter = cloud_app._LoginRateLimiter(clock=clock, max_ips=2)
    for _ in range(5):
        assert limiter.retry_after(IP_A, EMAIL) == 0
    clock.now = 1
    assert limiter.retry_after(IP_B, EMAIL) == 0
    assert limiter.retry_after(IP_C, EMAIL) == 59
    assert len(limiter._history) == 2
    assert limiter.retry_after(IP_A, EMAIL) == 59
    # A rejected attempt cannot keep the older bucket alive indefinitely.
    clock.now = 60
    assert limiter.retry_after(IP_C, EMAIL) == 0
    assert len(limiter._history) == 2
    assert IP_A not in limiter._history


def test_concurrent_same_account_admits_only_five(cloud_app):
    limiter = cloud_app._LoginRateLimiter(clock=Clock())
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: limiter.retry_after(IP_A, EMAIL), range(50)))
    assert results.count(0) == 5
    assert results.count(60) == 45


def test_concurrent_rotating_accounts_admit_only_thirty(cloud_app):
    limiter = cloud_app._LoginRateLimiter(clock=Clock())
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(
            lambda i: limiter.retry_after(IP_A, f"state-{i}@example.com"),
            range(50),
        ))
    assert results.count(0) == 30
    assert results.count(60) == 20


def test_ip_and_email_normalization_and_missing_address(cloud_app):
    limiter = cloud_app._LoginRateLimiter(clock=Clock())
    for _ in range(5):
        assert limiter.retry_after(IP_A, EMAIL) == 0
    assert limiter.retry_after("::ffff:" + IP_A, " " + EMAIL.upper() + " ") == 60
    for _ in range(5):
        assert limiter.retry_after(None, EMAIL) == 0
    assert limiter.retry_after("not-an-ip", EMAIL) == 60


def test_endpoint_recovers_after_window_without_upstream_calls_while_blocked(
    cloud_app, monkeypatch
):
    clock = Clock()
    limiter = cloud_app._LoginRateLimiter(clock=clock)
    monkeypatch.setattr(cloud_app, "_login_rate_limiter", limiter)
    upstream = Mock(side_effect=HTTPException(401, "Request declined by the service."))
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    with TestClient(cloud_app.app) as client:
        data = {"email": EMAIL, "password": "synthetic-test-password"}
        for _ in range(5):
            assert client.post("/session", json=data).status_code == 401
        response = client.post("/session", json=data)
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"
        assert response.headers["Cache-Control"] == "no-store"
        assert upstream.call_count == 5
        clock.now = 60
        assert client.post("/session", json=data).status_code == 401
        assert upstream.call_count == 6
