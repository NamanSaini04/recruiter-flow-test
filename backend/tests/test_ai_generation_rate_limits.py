"""Offline regression contract for AI generation dispatch.

Local starter policy: 5 attempts/operation/recruiter and 10 combined
attempts/recruiter in a rolling 60-second window. Only authorized,
valid, enabled dispatch attempts consume budget, including provider errors.

Real FastAPI request parsing and the real identity dependency are used.
Supabase identity, authorization/snapshot reads and all generation functions
are mocked; nothing calls a live AI provider or modifies recruiter records.
"""
from types import SimpleNamespace
from unittest.mock import Mock, sentinel
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


OWNER_A = "0a9c9000-0000-4000-8000-000000000001"
OWNER_B = "0a9c9000-0000-4000-8000-000000000002"
CLIENT_A = "0a9c9000-0000-4000-8000-000000000011"
CLIENT_A2 = "0a9c9000-0000-4000-8000-000000000012"
CLIENT_B = "0a9c9000-0000-4000-8000-000000000013"
JOB = "0a9c9000-0000-4000-8000-000000000021"

TOKEN_A = "synthetic-owner-a-token"
TOKEN_A2 = "synthetic-owner-a-second-token"
TOKEN_B = "synthetic-owner-b-token"

OPERATIONS = ("jd", "competencies", "screening")
PAIR_LIMIT = 5
COMBINED_LIMIT = 10
FLAGS = {
    "jd": "JD_AI_ENABLED",
    "competencies": "COMPETENCY_AI_ENABLED",
    "screening": "SCREENING_AI_ENABLED",
}


def payload(operation):
    jd = "Analyze transactional data and prepare accurate monthly reports."
    if operation == "jd":
        return {"job_description": jd}
    if operation == "competencies":
        return {"title": "Data Analyst", "job_description": jd}
    if operation == "screening":
        return {"expected_revision": 0}
    raise AssertionError("Unknown synthetic operation")


def url(operation, cid):
    prefix = f"/clients/{cid}"
    if operation == "jd":
        return prefix + "/jd-requirements"
    if operation == "competencies":
        return prefix + "/competencies"
    if operation == "screening":
        return prefix + f"/jobs/{JOB}/screening-questionnaire/generate"
    raise AssertionError("Unknown synthetic operation")


def generate(context, operation, *, token=TOKEN_A, cid=CLIENT_A, data=None,
             extra_headers=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    headers.update(extra_headers or {})
    return context.client.post(
        url(operation, cid), headers=headers,
        json=payload(operation) if data is None else data,
    )


def assert_limited(response):
    assert response.status_code == 429
    retry = response.headers.get("Retry-After", "")
    assert retry.isdecimal()
    assert 1 <= int(retry) <= 60
    directives = {part.strip().lower() for part in
                  response.headers.get("Cache-Control", "").split(",")}
    assert "no-store" in directives


def assert_provider_error(response):
    # Synthetic dispatch failure: confirms the request reached the mock
    # provider rather than being rejected before the quota boundary.
    assert response.status_code == 503
    assert response.json()["detail"] == "Synthetic provider failure."


def exhaust_operation(context, operation, *, token=TOKEN_A, cid=CLIENT_A):
    for _ in range(PAIR_LIMIT):
        assert_provider_error(generate(context, operation, token=token, cid=cid))


@pytest.fixture
def ai_api(cloud_app, monkeypatch):
    identities = {TOKEN_A: OWNER_A, TOKEN_A2: OWNER_A, TOKEN_B: OWNER_B}
    owners = {CLIENT_A: OWNER_A, CLIENT_A2: OWNER_A, CLIENT_B: OWNER_B}

    def verify_auth(method, path, token=None, **kwargs):
        assert (method, path) == ("GET", "/auth/v1/user"), "Unexpected upstream request"
        if token not in identities:
            raise HTTPException(401, "Session expired or invalid.")
        return {"id": identities[token]}

    def verify_access(client_id, user):
        owner, _ = user
        if owners.get(str(client_id)) != owner:
            raise HTTPException(404, "Client unavailable.")

    def snapshot(client_id, job_id, user, expected_revision):
        verify_access(client_id, user)
        if expected_revision != 0:
            raise HTTPException(409, "Competency framework changed.")
        # The synthetic provider aborts before inspecting this placeholder.
        return {"synthetic_generation_input": True}, "synthetic-approved-at"

    def fake_provider(*args, **kwargs):
        # Deliberately simulate a failure at the dispatch boundary. Existing
        # functional generation tests cover validated successful output models.
        raise HTTPException(503, "Synthetic provider failure.")

    auth = Mock(side_effect=verify_auth)
    access = Mock(side_effect=verify_access)
    snapshot_mock = Mock(side_effect=snapshot)
    monkeypatch.setattr(cloud_app, "cloud", auth)
    monkeypatch.setattr(cloud_app, "client_access", access)
    monkeypatch.setattr(cloud_app, "screening_generation_snapshot", snapshot_mock)
    providers = {
        "jd": Mock(side_effect=fake_provider),
        "competencies": Mock(side_effect=fake_provider),
        "screening": Mock(side_effect=fake_provider),
    }
    monkeypatch.setattr(cloud_app, "extract_requirements", providers["jd"])
    monkeypatch.setattr(cloud_app, "generate_competencies", providers["competencies"])
    monkeypatch.setattr(cloud_app, "generate_screening_questionnaire", providers["screening"])
    for flag in FLAGS.values():
        monkeypatch.setenv(flag, "true")

    with TestClient(cloud_app.app) as client:
        yield SimpleNamespace(
            client=client, module=cloud_app, providers=providers,
            auth=auth, access=access, snapshot=snapshot_mock,
        )


@pytest.mark.parametrize("operation", OPERATIONS)
def test_sixth_dispatch_blocked_before_provider(ai_api, operation):
    exhaust_operation(ai_api, operation)
    assert_limited(generate(ai_api, operation))
    assert ai_api.providers[operation].call_count == PAIR_LIMIT


def test_generation_quota_shared_across_clients_for_same_owner(ai_api):
    exhaust_operation(ai_api, "jd", cid=CLIENT_A)
    assert_limited(generate(ai_api, "jd", cid=CLIENT_A2))
    assert ai_api.providers["jd"].call_count == PAIR_LIMIT


def test_generation_quota_shared_across_sessions_and_ignores_owner_headers(ai_api):
    exhaust_operation(ai_api, "jd", token=TOKEN_A)
    assert_limited(generate(
        ai_api, "jd", token=TOKEN_A2,
        extra_headers={"X-Owner-ID": OWNER_B, "X-Forwarded-For": "192.0.2.20"},
    ))
    assert ai_api.providers["jd"].call_count == PAIR_LIMIT


def test_exhausted_owner_does_not_block_other_owner_on_same_ip(ai_api):
    exhaust_operation(ai_api, "jd")
    assert_limited(generate(ai_api, "jd"))
    assert_provider_error(generate(ai_api, "jd", token=TOKEN_B, cid=CLIENT_B))
    assert ai_api.providers["jd"].call_count == PAIR_LIMIT + 1


def test_combined_owner_budget_cannot_be_reset_by_switching_operation(ai_api):
    exhaust_operation(ai_api, "jd")
    exhaust_operation(ai_api, "competencies")
    assert_limited(generate(ai_api, "screening"))
    ai_api.providers["screening"].assert_not_called()
    assert sum(p.call_count for p in ai_api.providers.values()) == COMBINED_LIMIT


def test_successful_dispatches_also_consume_budget(ai_api):
    # Direct handler test isolates successful dispatch from response-model
    # serialization. Full response contracts are in existing API tests.
    module = ai_api.module
    provider = ai_api.providers["jd"]
    provider.side_effect = None
    provider.return_value = sentinel.valid_generation_result
    data = module.JDExtractionInput(**payload("jd"))
    for _ in range(PAIR_LIMIT):
        assert module.generate_jd_requirements(
            UUID(CLIENT_A), data, user=(OWNER_A, TOKEN_A)
        ) is sentinel.valid_generation_result
    with pytest.raises(HTTPException) as exc:
        module.generate_jd_requirements(UUID(CLIENT_A), data, user=(OWNER_A, TOKEN_A))
    assert exc.value.status_code == 429
    assert 1 <= int(exc.value.headers["Retry-After"]) <= 60
    assert provider.call_count == PAIR_LIMIT


def test_missing_and_invalid_identity_do_not_consume_generation_budget(ai_api):
    for _ in range(PAIR_LIMIT + 1):
        assert generate(ai_api, "jd", token=None).status_code == 401
        assert generate(ai_api, "jd", token="synthetic-invalid-token").status_code == 401
    ai_api.providers["jd"].assert_not_called()
    exhaust_operation(ai_api, "jd")
    assert ai_api.providers["jd"].call_count == PAIR_LIMIT


def test_foreign_client_access_does_not_consume_generation_budget(ai_api):
    for _ in range(PAIR_LIMIT + 1):
        assert generate(ai_api, "jd", cid=CLIENT_B).status_code == 404
    ai_api.providers["jd"].assert_not_called()
    exhaust_operation(ai_api, "jd", cid=CLIENT_A)
    assert ai_api.providers["jd"].call_count == PAIR_LIMIT


@pytest.mark.parametrize("operation", OPERATIONS)
def test_disabled_feature_does_not_consume_generation_budget(ai_api, operation, monkeypatch):
    monkeypatch.setenv(FLAGS[operation], "false")
    for _ in range(PAIR_LIMIT + 1):
        response = generate(ai_api, operation)
        assert response.status_code == 503
        assert response.json()["detail"] != "Synthetic provider failure."
    ai_api.providers[operation].assert_not_called()
    monkeypatch.setenv(FLAGS[operation], "true")
    exhaust_operation(ai_api, operation)
    assert ai_api.providers[operation].call_count == PAIR_LIMIT


def test_stale_screening_snapshot_does_not_consume_generation_budget(ai_api):
    for _ in range(PAIR_LIMIT + 1):
        assert generate(ai_api, "screening", data={"expected_revision": 1}).status_code == 409
    ai_api.providers["screening"].assert_not_called()
    exhaust_operation(ai_api, "screening")
    assert ai_api.providers["screening"].call_count == PAIR_LIMIT


@pytest.mark.parametrize("operation", OPERATIONS)
def test_invalid_request_body_does_not_consume_generation_budget(ai_api, operation):
    for _ in range(PAIR_LIMIT + 1):
        assert generate(ai_api, operation, data={}).status_code == 422
    ai_api.providers[operation].assert_not_called()
    exhaust_operation(ai_api, operation)
    assert ai_api.providers[operation].call_count == PAIR_LIMIT
