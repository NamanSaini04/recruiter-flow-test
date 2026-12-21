"""Deterministic AI generation quota state and recovery checks."""
from concurrent.futures import ThreadPoolExecutor

from test_ai_generation_rate_limits import (
    ai_api, assert_limited, assert_provider_error, exhaust_operation,
    generate, OWNER_A, OWNER_B, TOKEN_A2, CLIENT_A2,
)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_operation_window_slides_and_rejections_do_not_extend_it(cloud_app):
    clock = Clock()
    limiter = cloud_app._AIGenerationRateLimiter(clock=clock)
    for t in (0, 10, 20, 30, 40):
        clock.now = t
        assert limiter.retry_after(OWNER_A, "jd") == 0
    clock.now = 50
    assert limiter.retry_after(OWNER_A, "jd") == 10
    clock.now = 59.9
    assert limiter.retry_after(OWNER_A, "jd") == 1
    clock.now = 60
    assert limiter.retry_after(OWNER_A, "jd") == 0
    clock.now = 61
    assert limiter.retry_after(OWNER_A, "jd") == 9


def test_combined_and_operation_windows_expire_at_different_times(cloud_app):
    clock = Clock()
    limiter = cloud_app._AIGenerationRateLimiter(clock=clock)
    for _ in range(5):
        assert limiter.retry_after(OWNER_A, "jd") == 0
    clock.now = 10
    for _ in range(5):
        assert limiter.retry_after(OWNER_A, "competencies") == 0
    clock.now = 20
    assert limiter.retry_after(OWNER_A, "screening") == 40
    clock.now = 60
    assert limiter.retry_after(OWNER_A, "screening") == 0
    assert limiter.retry_after(OWNER_A, "competencies") == 10
    clock.now = 70
    assert limiter.retry_after(OWNER_A, "competencies") == 0


def test_concurrent_same_operation_admits_only_five(cloud_app):
    limiter = cloud_app._AIGenerationRateLimiter(clock=Clock())
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: limiter.retry_after(OWNER_A, "jd"), range(50)))
    assert results.count(0) == 5
    assert results.count(60) == 45


def test_concurrent_mixed_operations_admit_at_most_ten(cloud_app):
    limiter = cloud_app._AIGenerationRateLimiter(clock=Clock())
    operations = ("jd", "competencies", "screening") * 20
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda op: (op, limiter.retry_after(OWNER_A, op)), operations))
    admitted = [op for op, wait in results if wait == 0]
    assert len(admitted) == 10
    assert all(admitted.count(op) <= 5 for op in set(operations))
    assert sum(wait == 60 for _, wait in results) == 50


def test_bounded_owner_store_preserves_live_quota_and_reclaims_idle_history(cloud_app):
    clock = Clock()
    limiter = cloud_app._AIGenerationRateLimiter(clock=clock, max_owners=2)
    owner_c = "0a9c9000-0000-4000-8000-000000000003"
    for _ in range(5):
        assert limiter.retry_after(OWNER_A, "jd") == 0
    clock.now = 10
    assert limiter.retry_after(OWNER_B, "jd") == 0
    assert limiter.retry_after(owner_c, "jd") == 50
    assert len(limiter._history) == 2
    assert limiter.retry_after(OWNER_A, "jd") == 50
    clock.now = 60
    assert limiter.retry_after(owner_c, "jd") == 0
    assert len(limiter._history) == 2


def test_endpoint_recovers_for_same_owner_using_another_session(ai_api, monkeypatch):
    clock = Clock()
    module = ai_api.module
    monkeypatch.setattr(module, "_ai_generation_rate_limiter",
                        module._AIGenerationRateLimiter(clock=clock))
    exhaust_operation(ai_api, "jd")
    assert_limited(generate(ai_api, "jd", token=TOKEN_A2, cid=CLIENT_A2))
    assert ai_api.providers["jd"].call_count == 5
    clock.now = 60
    assert_provider_error(generate(ai_api, "jd", token=TOKEN_A2, cid=CLIENT_A2))
    assert ai_api.providers["jd"].call_count == 6
