"""Deterministic public application quota-state tests."""
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from test_public_application_rate_limits import (
    public_api, submission_api, client_at, public_path, submit,
    assert_limited, assert_received, exhaust_pair, exhaust_reads,
    IP_A, IP_B, LINK, OTHER_LINK,
)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_read_window_slides_without_extending_on_rejection(cloud_app):
    clock = Clock()
    limiter = cloud_app._PublicRequisitionReadLimiter(clock=clock)
    for _ in range(30):
        assert limiter.retry_after(IP_A, "public-read") == 0
    clock.now = 10
    for _ in range(30):
        assert limiter.retry_after(IP_A, "public-read") == 0
    clock.now = 59.9
    assert limiter.retry_after(IP_A, "public-read") == 1
    clock.now = 60
    for _ in range(30):
        assert limiter.retry_after(IP_A, "public-read") == 0
    assert limiter.retry_after(IP_A, "public-read") == 10


def test_submission_pair_and_ip_windows_expire_independently(cloud_app):
    clock = Clock()
    limiter = cloud_app._PublicApplicationSubmitLimiter(clock=clock)
    for _ in range(5):
        assert limiter.retry_after(IP_A, str(LINK)) == 0
    clock.now = 10
    for i in range(15):
        assert limiter.retry_after(IP_A, str(UUID(int=4000 + i))) == 0
    clock.now = 20
    assert limiter.retry_after(IP_A, str(OTHER_LINK)) == 40
    clock.now = 60
    for _ in range(5):
        assert limiter.retry_after(IP_A, str(LINK)) == 0
    assert limiter.retry_after(IP_A, str(OTHER_LINK)) == 10
    clock.now = 70
    assert limiter.retry_after(IP_A, str(OTHER_LINK)) == 0
    assert limiter.retry_after(IP_A, str(LINK)) == 50


def test_concurrent_same_link_admits_no_more_than_five(cloud_app):
    limiter = cloud_app._PublicApplicationSubmitLimiter(clock=Clock())
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(
            lambda _: limiter.retry_after(IP_A, str(LINK)), range(50)
        ))
    assert results.count(0) == 5
    assert results.count(60) == 45


def test_concurrent_rotating_links_admit_no_more_than_twenty(cloud_app):
    limiter = cloud_app._PublicApplicationSubmitLimiter(clock=Clock())
    links = [str(UUID(int=5000 + i % 10)) for i in range(100)]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(
            lambda link: (link, limiter.retry_after(IP_A, link)), links
        ))
    admitted = [link for link, wait in results if wait == 0]
    assert len(admitted) == 20
    assert all(admitted.count(link) <= 5 for link in set(links))
    assert sum(wait == 60 for _, wait in results) == 80


def test_bounded_ip_store_preserves_active_quota_and_reclaims_idle_entries(cloud_app):
    clock = Clock()
    limiter = cloud_app._PublicApplicationSubmitLimiter(clock=clock, max_ips=2)
    for _ in range(5):
        assert limiter.retry_after(IP_A, str(LINK)) == 0
    clock.now = 10
    assert limiter.retry_after(IP_B, str(LINK)) == 0
    other = "192.0.2.30"
    assert limiter.retry_after(other, str(LINK)) == 50
    assert len(limiter._history) == 2
    # IPv4-mapped IPv6 must not open a fresh quota.
    assert limiter.retry_after("::ffff:" + IP_A, str(LINK)) == 50
    clock.now = 60
    assert limiter.retry_after(other, str(LINK)) == 0
    assert len(limiter._history) == 2


def test_http_read_and_submission_independently_recover(submission_api, monkeypatch):
    clock = Clock()
    module = submission_api.module
    monkeypatch.setattr(module, "_public_requisition_read_limiter",
                        module._PublicRequisitionReadLimiter(clock=clock))
    monkeypatch.setattr(module, "_public_application_submit_limiter",
                        module._PublicApplicationSubmitLimiter(clock=clock))
    with client_at(module.app, IP_A) as client:
        exhaust_reads(client)
        assert_limited(client.get(public_path()))
        clock.now = 10
        exhaust_pair(client)
        assert_limited(submit(client))
        clock.now = 60
        assert client.get(public_path()).status_code == 404
        assert_limited(submit(client))
        clock.now = 70
        assert_received(submit(client))
    assert submission_api.cloud.call_count == 61
    assert submission_api.lookup.call_count == 6
    assert submission_api.parse.await_count == 6
    assert submission_api.save.call_count == 6
