"""Fictional HUNT profiles; no provider or Supabase network calls."""
from copy import deepcopy
import asyncio
from types import SimpleNamespace
import json
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.hunt_search import HuntProviderError, HuntSearchInput, normalize_profile_url, search_profiles

OWNER, CLIENT, JOB, CANDIDATE, APPLICATION = map(str, (uuid4() for _ in range(5)))
ROOT = f"/clients/{CLIENT}/jobs/{JOB}/hunt"
URL = "https://www.linkedin.com/in/fictional-person/"
SOURCE = {"source_url": URL, "source_title": "Fictional Person - Data Engineer", "source_provider": "serper"}
CAND = {**SOURCE, "source_provider": "recruiter_submitted", "id": CANDIDATE, "job_id": JOB, "status": "Hunted", "linked_application_id": None,
        "link_revision": 0, "created_by": OWNER, "created_at": "2026-12-23T10:00:00Z"}


@pytest.mark.parametrize("url,expected", [
    ("https://linkedin.com/in/Fictional-Person?trk=tracking", URL),
    ("https://www.linkedin.com/in/fictional-person/", URL),
    ("http://linkedin.com/in/fictional-person", None),
    ("https://linkedin.com.evil.test/in/fictional-person", None),
    ("https://user@linkedin.com/in/fictional-person", None),
    ("https://www.linkedin.com:443/in/fictional-person", None),
    ("https://linkedin.com/company/fictional", None),
    ("https://linkedin.com/in/../../private", None),
])
def test_source_urls_are_public_canonical_profiles(url, expected):
    assert normalize_profile_url(url) == expected


@pytest.mark.parametrize("body", [{}, {"limit": True, "job_title": "Engineer"},
                                  {"limit": 1000, "job_title": "Engineer"},
                                  {"target_companies": ",,,"},
                                  {"job_title": 'engineer" OR anything'},
                                  {"job_title": "Engineer", "unexpected": "data"}])
def test_search_filters_fail_closed(body):
    with pytest.raises(ValidationError):
        HuntSearchInput.model_validate(body)


def test_provider_uses_fixed_endpoint_discards_snippets_and_deduplicates(monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.setenv("HUNT_SEARCH_PROVIDER", "serper")
    monkeypatch.setenv("SERPER_API_KEY", "fictional-key")
    captured = []
    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={"organic": [
            {"link": "https://linkedin.com/in/Fictional-Person?trk=x", "title": SOURCE["source_title"], "snippet": "unverified sensitive text"},
            {"link": URL, "title": "duplicate"}, {"link": "https://evil.test/a", "title": "Not a profile"},
        ]})
    real_client = httpx.Client
    monkeypatch.setattr(hunt_search.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    filters = HuntSearchInput(job_title="Data Engineer", location="Dubai", target_companies="Fictional Co", keywords="Python", relevant_experience="analytics", limit=25)
    assert search_profiles(filters) == [SOURCE]
    assert str(captured[0].url) == "https://google.serper.dev/search"
    assert b'"num":25' in captured[0].content
    assert "unverified sensitive text" not in str(search_profiles(filters))


def test_provider_disabled_and_malformed_response_fail_closed(monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.delenv("HUNT_SEARCH_PROVIDER", raising=False)
    with pytest.raises(HuntProviderError):
        search_profiles(HuntSearchInput(job_title="Engineer"))


@pytest.mark.parametrize("payload", [{}, {"organic": None}, {"organic": {}}])
def test_provider_rejects_missing_or_invalid_organic(payload, monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.setenv("HUNT_SEARCH_PROVIDER", "serper")
    monkeypatch.setenv("SERPER_API_KEY", "fictional")
    real_client = httpx.Client
    monkeypatch.setattr(hunt_search.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)), **kw))
    with pytest.raises(HuntProviderError):
        search_profiles(HuntSearchInput(job_title="Engineer"))


@pytest.mark.parametrize("bad_title", ["Person\u202eTitle", "Person\x85Title", "Person\nTitle"])
def test_provider_discards_titles_with_unicode_controls(bad_title, monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.setenv("HUNT_SEARCH_PROVIDER", "serper")
    monkeypatch.setenv("SERPER_API_KEY", "fictional")
    real_client = httpx.Client
    monkeypatch.setattr(hunt_search.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"organic": [{"link": URL, "title": bad_title}]})), **kw))
    assert search_profiles(HuntSearchInput(job_title="Engineer")) == []


def test_provider_stops_a_slow_stream(monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.setenv("HUNT_SEARCH_PROVIDER", "serper")
    monkeypatch.setenv("SERPER_API_KEY", "fictional")
    real_client = httpx.Client
    monkeypatch.setattr(hunt_search.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"organic": []})), **kw))
    monkeypatch.setattr(hunt_search, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 21])))
    with pytest.raises(HuntProviderError):
        search_profiles(HuntSearchInput(job_title="Engineer"))


@pytest.mark.parametrize("limit", [10, 25, 50, 100])
def test_supported_search_limits_and_company_terms(limit, monkeypatch):
    import backend.hunt_search as hunt_search
    monkeypatch.setenv("HUNT_SEARCH_PROVIDER", "serper"); monkeypatch.setenv("SERPER_API_KEY", "fictional")
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"organic": []})
    real_client = httpx.Client
    monkeypatch.setattr(hunt_search.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    assert search_profiles(HuntSearchInput(target_companies="Company One, Company Two", limit=limit)) == []
    assert requests[0]["num"] == limit
    assert '("Company One" OR "Company Two")' in requests[0]["q"]


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "client_access", Mock())
    role = {"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Active"}
    def cloud_reply(method, path, token, **kwargs):
        return 0 if path == "/rest/v1/rpc/consume_hunt_search_quota" else [role]
    cloud = Mock(side_effect=cloud_reply); monkeypatch.setattr(cloud_app, "cloud", cloud)
    monkeypatch.setattr(cloud_app, "_hunt_search_rate_limiter", cloud_app._HuntSearchRateLimiter())
    monkeypatch.setattr(cloud_app, "_hunt_provider_dispatch_limiter", cloud_app._HuntProviderDispatchLimiter())
    provider = Mock(return_value=[SOURCE]); monkeypatch.setattr(cloud_app, "search_profiles", provider)
    return cloud_app, TestClient(cloud_app.app), cloud, provider


def test_search_is_authenticated_owned_rate_limited_and_uncached(api):
    module, client, cloud, provider = api
    r = client.post(ROOT + "/search", json={"job_title": "Engineer", "limit": 10})
    assert r.status_code == 200 and r.json()["results"] == [SOURCE] and r.headers["cache-control"] == "no-store"
    assert cloud.call_args_list[0].args == ("GET", "/rest/v1/talent_roles", "fictional-token")
    assert cloud.call_args_list[1].args == ("POST", "/rest/v1/rpc/consume_hunt_search_quota", "fictional-token")
    for _ in range(4): assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 200
    assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 429
    assert provider.call_count == 5


def test_search_rejects_other_owner_before_provider(api):
    _, client, cloud, provider = api
    cloud.side_effect = None
    cloud.return_value = [{"id": JOB, "client_id": CLIENT, "owner_id": str(uuid4()), "status": "Active"}]
    assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 404
    provider.assert_not_called()


def test_search_rejects_inactive_job_before_provider(api):
    _, client, cloud, provider = api
    cloud.side_effect = None
    cloud.return_value = [{"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Draft"}]
    assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 409
    provider.assert_not_called()


def test_hunt_disabled_and_unauthenticated(api, monkeypatch):
    module, client, _, provider = api
    monkeypatch.setenv("HUNT_ENABLED", "false")
    assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 503
    module.app.dependency_overrides.clear()
    assert client.post(ROOT + "/search", json={"job_title": "Engineer"}).status_code == 401
    provider.assert_not_called()


def test_provider_failure_has_generic_error(api):
    module, client, _, provider = api
    provider.side_effect = module.HuntProviderError("fictional-secret should not appear")
    r = client.post(ROOT + "/search", json={"job_title": "Engineer"})
    assert r.status_code == 503 and "fictional-secret" not in r.text
    assert module._hunt_provider_dispatch_limiter._in_flight == 0


@pytest.mark.parametrize("quota,expected", [(25, 429), (-1, 503), (61, 503), (True, 503), (None, 503), ("0", 503)])
def test_search_fails_closed_when_shared_quota_denies_or_is_invalid(api, quota, expected):
    module, client, cloud, provider = api
    role = {"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Active"}
    cloud.side_effect = lambda method, path, token, **kw: quota if path.endswith("consume_hunt_search_quota") else [role]
    response = client.post(ROOT + "/search", json={"job_title": "Engineer"})
    assert response.status_code == expected
    if expected == 429:
        assert response.headers["retry-after"] == "25"
    provider.assert_not_called()
    assert module._hunt_provider_dispatch_limiter._in_flight == 0


def test_search_fails_closed_when_shared_quota_is_unavailable(api):
    module, client, cloud, provider = api
    role = {"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Active"}
    def quota_failure(method, path, token, **kw):
        if path.endswith("consume_hunt_search_quota"):
            raise module.HTTPException(503, "fictional internal error")
        return [role]
    cloud.side_effect = quota_failure
    response = client.post(ROOT + "/search", json={"job_title": "Engineer"})
    assert response.status_code == 503 and "fictional internal error" not in response.text
    provider.assert_not_called()
    assert module._hunt_provider_dispatch_limiter._in_flight == 0


def test_provider_budget_and_concurrency_are_bounded_per_process(api):
    module, _, _, _ = api
    now = [0]
    limiter = module._HuntProviderDispatchLimiter(clock=lambda: now[0])
    for _ in range(limiter.MAX_IN_FLIGHT):
        assert limiter.acquire() == 0
    assert limiter.acquire() == 1
    for _ in range(limiter.MAX_IN_FLIGHT):
        limiter.release()
    for _ in range(limiter.LIMIT - limiter.MAX_IN_FLIGHT):
        assert limiter.acquire() == 0
        limiter.release()
    assert limiter.acquire() == 60
    now[0] = 60
    assert limiter.acquire() == 0
    limiter.release()


@pytest.mark.parametrize("headers", [[], [(b"transfer-encoding", b"chunked")], [(b"content-length", b"1")]])
def test_search_body_limit_enforces_actual_stream_size_without_content_length(api, headers):
    module, _, _, _ = api
    called, sent = [], []
    async def downstream(scope, receive, send):
        called.append(True)
    incoming = iter([
        {"type": "http.request", "body": b" " * 4096, "more_body": True},
        {"type": "http.request", "body": b" " * 4097, "more_body": False},
    ])
    async def receive():
        return next(incoming)
    async def send(message):
        sent.append(message)
    scope = {"type": "http", "method": "POST", "path": ROOT + "/search", "headers": headers}
    asyncio.run(module.HuntSearchBodyLimitMiddleware(downstream)(scope, receive, send))
    assert not called
    assert sent[0]["status"] == 413


def test_search_body_limit_rejects_oversized_valid_json_before_provider(api):
    _, client, _, provider = api
    response = client.post(ROOT + "/search", json={"job_title": " " * 10000 + "Engineer"})
    assert response.status_code == 413
    provider.assert_not_called()


def test_save_duplicate_and_reject_wrong_tenant_response(api, monkeypatch):
    module, client, _, _ = api
    rpc = Mock(return_value={"candidate": deepcopy(CAND), "created": False})
    monkeypatch.setattr(module, "hunt_rpc", rpc)
    r = client.post(ROOT + "/candidates", json={"source_url": URL, "source_title": SOURCE["source_title"]})
    assert r.status_code == 200 and r.json()["created"] is False
    assert rpc.call_args.args[0] == "save_hunt_candidate"
    bad = deepcopy(CAND); bad["job_id"] = str(uuid4()); rpc.return_value = {"candidate": bad, "created": True}
    assert client.post(ROOT + "/candidates", json={"source_url": URL, "source_title": SOURCE["source_title"]}).status_code == 502
    assert client.post(ROOT + "/candidates", json={"source_url": "https://evil.test/", "source_title": "title"}).status_code == 422
    assert client.post(ROOT + "/candidates", json={"source_url": URL, "source_title": "Person\u202eEngineer"}).status_code == 422


def test_stage_history_and_explicit_application_link(api, monkeypatch):
    module, client, _, _ = api
    rpc = Mock(return_value={"stage": "Under Review", "event_id": 1}); monkeypatch.setattr(module, "hunt_rpc", rpc)
    path = ROOT + f"/candidates/{CANDIDATE}"
    assert client.post(path + "/stage", json={"expected_stage": "Hunted", "new_stage": "Under Review", "reason": "   "}).status_code == 422
    assert client.post(path + "/stage", json={"expected_stage": "Hunted", "new_stage": "Under Review", "reason": "\u202e"}).status_code == 422
    assert client.post(path + "/stage", json={"expected_stage": "Hunted", "new_stage": "Under Review", "reason": "Reviewed profile"}).status_code == 200
    assert rpc.call_args.args[-1]["p_expected_stage"] == "Hunted"
    rpc.return_value = {"linked_application_id": APPLICATION, "link_revision": 1, "event_id": 2}
    body = {"expected_application_id": None, "expected_link_revision": 0, "application_id": APPLICATION, "reason": "Confirmed same person"}
    assert client.post(path + "/application", json=body).status_code == 422
    assert client.post(path + "/application", json={**body, "confirmed_same_person": "true"}).status_code == 422
    assert client.post(path + "/application", json={**body, "confirmed_same_person": True, "reason": "\u202e"}).status_code == 422
    r = client.post(path + "/application", json={**body, "confirmed_same_person": True})
    assert r.status_code == 200 and r.json()["linked_application_id"] == APPLICATION
    assert rpc.call_args.args[-1]["p_confirmed_same_person"] is True
    rpc.return_value = {"linked_application_id": APPLICATION, "link_revision": 3, "event_id": 3}
    assert client.post(path + "/application", json={**body, "confirmed_same_person": True}).status_code == 502
    assert client.post(path + "/application", json={**body, "expected_link_revision": True, "confirmed_same_person": True}).status_code == 422
    rpc.return_value = {"events": [{"id": 1, "action": "stage", "previous_value": "Hunted", "updated_value": "Under Review", "reason": "Reviewed profile", "actor_id": OWNER, "created_at": "2026-12-23T10:00:00Z"}], "has_more": False}
    assert client.get(path + "/history").status_code == 200


def test_existing_assessment_generation_guard_remains_restricted(api, monkeypatch):
    module, _, _, _ = api
    monkeypatch.delenv("CANDIDATE_ASSESSMENT_AI_ENABLED", raising=False)
    with pytest.raises(module.HTTPException) as error:
        module.require_assessment_generation_mode(uuid4())
    assert error.value.status_code == 503
