"""Offline regression contract for public requisition and candidate intake.

Starter rolling 60-second quotas:
  GET: 60 per IP across all links.
  POST: 5 per IP/link and 20 per IP across all links.
The budgets are independent. Count admitted attempts even if the link is
unavailable or candidate input fails validation. Reject excess requests
before expensive provider, parsing or storage work.

All provider calls, candidate parsing and storage writes are mocked.
No live credentials, real candidates, database or storage are used.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


IP_A = "192.0.2.10"
IP_B = "192.0.2.20"
LINK = UUID(int=100)
OTHER_LINK = UUID(int=101)
READ_LIMIT = 60
PAIR_LIMIT = 5
POST_IP_LIMIT = 20


def client_at(app, ip):
    """Set a synthetic ASGI peer address independently of request headers."""
    async def with_client_address(scope, receive, send):
        if scope["type"] == "http":
            scope = dict(scope, client=(ip, 12345))
        await app(scope, receive, send)

    return TestClient(with_client_address)


def public_path(link=LINK):
    return f"/public/requisitions/{link}"


def submit(client, link=LINK, **kwargs):
    return client.post(public_path(link) + "/applications", **kwargs)


def assert_limited(response):
    assert response.status_code == 429, response.status_code
    retry = response.headers.get("Retry-After", "")
    assert retry.isdecimal(), "429 must include whole-second Retry-After"
    assert 1 <= int(retry) <= 60
    directives = {part.strip().lower() for part in
                  response.headers.get("Cache-Control", "").split(",")}
    assert "no-store" in directives


def assert_received(response):
    assert response.status_code == 202, response.status_code
    assert response.json() == {"status": "received"}


@pytest.fixture
def public_api(cloud_app, monkeypatch):
    monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "true")
    monkeypatch.setenv("SUPABASE_CANDIDATE_SERVICE_KEY", "sb_secret_test_only")

    # Real public GET handler sees an unavailable synthetic link.
    upstream = Mock(return_value=[])
    lookup = Mock(return_value=SimpleNamespace(
        questions=[SimpleNamespace(question_id=1)]
    ))
    parser = AsyncMock(return_value=(
        SimpleNamespace(answers=[SimpleNamespace(question_id=1)]),
        b"%PDF-1.4\nsynthetic fixture\n%%EOF\n",
    ))
    save = Mock(return_value={"status": "received"})
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    monkeypatch.setattr(cloud_app, "parse_candidate_request", parser)
    monkeypatch.setattr(cloud_app, "upload_and_save_candidate", save)
    return SimpleNamespace(
        module=cloud_app, app=cloud_app.app, cloud=upstream,
        lookup=lookup, parse=parser, save=save,
    )


@pytest.fixture
def submission_api(public_api, monkeypatch):
    # Existing FastAPI GET registration retains the real handler.
    # Only the POST handler's internal lookup uses this successful stub.
    monkeypatch.setattr(public_api.module, "public_requisition", public_api.lookup)
    return public_api


def assert_no_intake(api):
    api.parse.assert_not_awaited()
    api.save.assert_not_called()


def assert_dispatches(api, count):
    assert api.lookup.call_count == count
    assert api.parse.await_count == count
    assert api.save.call_count == count


def exhaust_pair(client, link=LINK):
    for _ in range(PAIR_LIMIT):
        assert_received(submit(client, link))


def exhaust_reads(client):
    for i in range(READ_LIMIT):
        assert client.get(public_path(UUID(int=1000 + i))).status_code == 404


def test_first_valid_submission_preserved(submission_api):
    with client_at(submission_api.app, IP_A) as client:
        assert_received(submit(client))
    assert_dispatches(submission_api, 1)


def test_first_unavailable_public_read_preserved(public_api):
    with client_at(public_api.app, IP_A) as client:
        assert client.get(public_path()).status_code == 404
    public_api.cloud.assert_called_once()
    assert_no_intake(public_api)


def test_sixth_submission_blocked_before_lookup_parse_or_save(submission_api):
    with client_at(submission_api.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(submit(client))
    assert_dispatches(submission_api, 5)


def test_other_link_same_ip_retains_its_pair_budget(submission_api):
    with client_at(submission_api.app, IP_A) as client:
        exhaust_pair(client)
        assert_limited(submit(client))
        assert_received(submit(client, OTHER_LINK))
    assert_dispatches(submission_api, 6)


def test_other_ip_can_submit_same_link(submission_api):
    with client_at(submission_api.app, IP_A) as a:
        exhaust_pair(a)
        assert_limited(submit(a))
    with client_at(submission_api.app, IP_B) as b:
        assert_received(submit(b))
    assert_dispatches(submission_api, 6)


def test_post_ip_cap_across_rotating_links_and_spoofed_headers(submission_api):
    with client_at(submission_api.app, IP_A) as a:
        for i in range(POST_IP_LIMIT):
            assert_received(submit(a, UUID(int=2000 + i)))
        assert_limited(submit(
            a, UUID(int=3000),
            headers={"X-Forwarded-For": IP_B, "X-Real-IP": IP_B},
        ))
    assert_dispatches(submission_api, POST_IP_LIMIT)
    with client_at(submission_api.app, IP_B) as b:
        assert_received(submit(b, UUID(int=3000)))
    assert_dispatches(submission_api, POST_IP_LIMIT + 1)


def test_parse_rejections_consume_post_budget(submission_api):
    submission_api.parse.side_effect = HTTPException(422, "Synthetic invalid input.")
    with client_at(submission_api.app, IP_A) as client:
        for _ in range(PAIR_LIMIT):
            assert submit(client).status_code == 422
        assert_limited(submit(client))
    assert submission_api.lookup.call_count == PAIR_LIMIT
    assert submission_api.parse.await_count == PAIR_LIMIT
    submission_api.save.assert_not_called()


def test_unavailable_links_consume_post_budget(public_api):
    with client_at(public_api.app, IP_A) as client:
        for _ in range(PAIR_LIMIT):
            assert submit(client).status_code == 404
        assert_limited(submit(client))
    assert public_api.cloud.call_count == PAIR_LIMIT
    assert_no_intake(public_api)


def test_get_ip_cap_across_rotating_links_and_spoofed_headers(public_api):
    with client_at(public_api.app, IP_A) as a:
        exhaust_reads(a)
        assert_limited(a.get(
            public_path(UUID(int=3000)),
            headers={"X-Forwarded-For": IP_B, "X-Real-IP": IP_B},
        ))
    assert public_api.cloud.call_count == READ_LIMIT
    with client_at(public_api.app, IP_B) as b:
        assert b.get(public_path(UUID(int=3000))).status_code == 404
    assert public_api.cloud.call_count == READ_LIMIT + 1
    assert_no_intake(public_api)


def test_exhausted_get_budget_does_not_block_internal_post_lookup(public_api):
    with client_at(public_api.app, IP_A) as client:
        exhaust_reads(client)
        assert_limited(client.get(public_path()))
        # The actual POST handler calls public_requisition internally.
        assert submit(client).status_code == 404
    assert public_api.cloud.call_count == READ_LIMIT + 1
    assert_no_intake(public_api)


def test_exhausted_post_budget_does_not_reduce_get_budget(public_api):
    with client_at(public_api.app, IP_A) as client:
        for _ in range(PAIR_LIMIT):
            assert submit(client).status_code == 404
        assert_limited(submit(client))
        exhaust_reads(client)
        assert_limited(client.get(public_path()))
    assert public_api.cloud.call_count == PAIR_LIMIT + READ_LIMIT
    assert_no_intake(public_api)


def test_disabled_intake_does_not_consume_post_quota(submission_api, monkeypatch):
    with client_at(submission_api.app, IP_A) as client:
        monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "false")
        for _ in range(PAIR_LIMIT + 1):
            assert submit(client).status_code == 503
        assert_dispatches(submission_api, 0)
        monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "true")
        exhaust_pair(client)
    assert_dispatches(submission_api, PAIR_LIMIT)


def test_malformed_uuid_never_invokes_provider_or_parser(public_api):
    with client_at(public_api.app, IP_A) as client:
        assert client.get(public_path("not-a-uuid")).status_code == 422
        assert submit(client, "not-a-uuid").status_code == 422
    public_api.cloud.assert_not_called()
    public_api.lookup.assert_not_called()
    assert_no_intake(public_api)


def test_health_unaffected_by_public_read_activity(public_api):
    with client_at(public_api.app, IP_A) as client:
        exhaust_reads(client)
        assert client.get("/health").status_code == 200
    assert public_api.cloud.call_count == READ_LIMIT
