"""Fictional assessment inputs and mocked providers; no network calls."""
import json
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
import httpx
from fastapi.testclient import TestClient

from competency_framework import CompetencyFramework
from candidate_applications import candidate_service_headers as real_candidate_service_headers
from candidate_assessment_result import CandidateAssessmentResult, validate_assessment_for_framework
from candidate_assessment_generator import CandidateAssessmentDraft
import hunt_assessment

OWNER, CLIENT, JOB, CANDIDATE, APPLICATION, REQUEST, SESSION = [str(uuid4()) for _ in range(7)]
FRAMEWORK = {"competencies": [{"name": "Python", "description": "Data analysis", "weight": 100}]}
TEXT = "Built a fictional Python data pipeline."
RESULT = {"competencies": [{"competency_name": "Python", "score": 70,
    "evidence": [{"source": "recruiter_submitted_unverified", "question_id": None, "quote": TEXT}],
    "rationale": "Relevant claimed experience.", "missing_evidence": []}]}
RECORD = {"id": REQUEST, "candidate_id": CANDIDATE, "job_id": JOB, "version": 1,
    "competency_revision": 1, "competency_framework": FRAMEWORK, "evidence_text": TEXT,
    "evidence_source": "recruiter_submitted_unverified", "model_id": "fictional-model", "rubric_version": "v1",
    "assessment_result": RESULT, "overall_score": 70, "coverage": 100, "generated_by": OWNER,
    "generated_at": "2026-12-23T10:00:00Z"}
ROOT = f"/clients/{CLIENT}/jobs/{JOB}/hunt/candidates/{CANDIDATE}"
BODY = {"request_id": REQUEST, "evidence_text": TEXT, "evidence_attested": True, "not_search_snippet": True}


def test_hunt_evidence_is_not_accepted_as_apply_evidence():
    assessment = CandidateAssessmentResult.model_validate(RESULT)
    with pytest.raises(ValueError, match="unsupported evidence source"):
        validate_assessment_for_framework(assessment, CompetencyFramework.model_validate(FRAMEWORK))
    hunt_assessment.validate_hunt_assessment(assessment, CompetencyFramework.model_validate(FRAMEWORK), TEXT)


def test_hunt_engine_uses_only_unverified_supplied_evidence(monkeypatch):
    # Exercise the legacy structured draft against a fake provider only; the
    # independent privacy-stop tests do not override the production guard.
    monkeypatch.setattr(hunt_assessment, "require_verified_candidate_inputs", lambda: None)
    monkeypatch.setenv("CANDIDATE_ASSESSMENT_AI_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "fictional")
    monkeypatch.setenv("OPENAI_MODEL", "fictional-model")
    calls = []
    options = []
    draft = CandidateAssessmentDraft.model_validate({"competencies": [{"competency_name": "Python", "score": 70,
        "evidence_ids": ["RECRUITER_001"], "rationale": "Relevant claimed experience.", "missing_evidence": []}]})
    @contextmanager
    def fake_openai(**kwargs):
        options.append(kwargs)
        def parse(**request):
            calls.append(request)
            return SimpleNamespace(status="completed", output_parsed=draft)
        yield SimpleNamespace(responses=SimpleNamespace(parse=parse))
    monkeypatch.setattr(hunt_assessment, "OpenAI", fake_openai)
    result = hunt_assessment.generate_hunt_assessment(CompetencyFramework.model_validate(FRAMEWORK), TEXT)
    assert result.model_dump() == RESULT
    payload = json.loads(calls[0]["input"][1]["content"])
    assert set(payload) == {"competencies", "recruiter_submitted_unverified_evidence"}
    assert calls[0]["store"] is False
    assert options[0]["base_url"] == "https://api.openai.com/v1"
    assert payload["recruiter_submitted_unverified_evidence"][0]["text"] == TEXT


@pytest.mark.parametrize("text", [" \n ", "A\u202eB", "a" * 10001, "a\n" * 101])
def test_hunt_evidence_rejects_empty_invisible_or_unbounded_input(text):
    with pytest.raises(ValueError):
        hunt_assessment.normalize_hunt_evidence(text)


@pytest.fixture
def api(cloud_app, monkeypatch):
    # The fake-provider reservation and recovery contract is tested beneath
    # the production safety stop; dedicated tests leave the guard intact.
    monkeypatch.setattr(cloud_app, "require_candidate_generation_privacy", lambda: None)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "require_recruiter_assessment_mode", lambda: "fictional-model")
    monkeypatch.setattr(cloud_app, "require_isolated_recruiter_assessment_access", lambda: None)
    monkeypatch.setattr(cloud_app, "require_hunt_job", lambda *args: "fictional-token")
    monkeypatch.setattr(cloud_app, "verified_assessment_session_id", lambda *args: SESSION)
    monkeypatch.setattr(cloud_app, "candidate_service_headers", lambda: {"apikey": "sb_secret_fictional"})
    monkeypatch.setattr(cloud_app, "_assessment_dispatch_limiter", cloud_app._HuntProviderDispatchLimiter())
    provider = Mock(return_value=CandidateAssessmentResult.model_validate(RESULT))
    monkeypatch.setattr(cloud_app, "generate_hunt_assessment", provider)
    reservation = {"state": "created", "request_id": REQUEST, "competency_revision": 1,
                   "competency_framework": FRAMEWORK, "evidence_text": TEXT,
                   "evidence_source": "recruiter_submitted_unverified"}
    state = {"reservation": reservation, "record": deepcopy(RECORD)}
    def cloud(method, path, token, **kwargs):
        if path.endswith("reserve_hunt_assessment"):
            return state["reservation"]
        if path == "/auth/v1/user":
            return {"id": OWNER}
        raise AssertionError("Unexpected mocked request")
    monkeypatch.setattr(cloud_app, "cloud", cloud)
    service = Mock(side_effect=lambda name, payload: deepcopy(state["record"]) if name == "finalize_hunt_assessment" else True)
    monkeypatch.setattr(cloud_app, "assessment_service_rpc", service)
    def rpc(name, *args):
        if name == "get_hunt_assessment":
            return {"assessment": deepcopy(state["record"]), "overrides": [], "events": [], "has_more": False, "is_latest": True}
        raise AssertionError("Unexpected mocked RPC")
    monkeypatch.setattr(cloud_app, "hunt_rpc", rpc)
    return cloud_app, TestClient(cloud_app.app), provider, service, state


def test_hunt_generation_and_identical_completed_retry_do_not_redispatch(api):
    _, client, provider, service, state = api
    response = client.post(ROOT + "/assessment", json=BODY)
    assert response.status_code == 201
    assert response.json()["assessment"]["assessment_id"] == REQUEST
    assert provider.call_count == 1 and service.call_count == 2
    state["reservation"] = {"state": "complete", "assessment": deepcopy(RECORD)}
    response = client.post(ROOT + "/assessment", json=BODY)
    assert response.status_code == 201 and provider.call_count == 1 and service.call_count == 3


@pytest.mark.parametrize("reservation,status", [({"state": "pending"}, 409), ({"state": "failed"}, 409), ({}, 503)])
def test_hunt_never_dispatches_for_existing_or_invalid_reservation(api, reservation, status):
    _, client, provider, service, state = api
    state["reservation"] = reservation
    assert client.post(ROOT + "/assessment", json=BODY).status_code == status
    provider.assert_not_called()
    service.assert_called_once_with("check_recruiter_assessment_service", {})


@pytest.mark.parametrize("change", [{"evidence_attested": False}, {"not_search_snippet": False},
                                    {"evidence_attested": 1}, {"evidence_text": "\u202e"},
                                    {"search_title": "Fictional title"}])
def test_hunt_rejects_unattested_or_unauthorized_evidence_inputs(api, change):
    _, client, provider, _, _ = api
    assert client.post(ROOT + "/assessment", json={**BODY, **change}).status_code == 422
    provider.assert_not_called()


def test_hunt_bad_provider_citations_fail_closed_and_release_slot(api):
    module, client, provider, service, _ = api
    bad = deepcopy(RESULT)
    bad["competencies"][0]["evidence"][0]["quote"] = "Invented quote"
    provider.return_value = CandidateAssessmentResult.model_validate(bad)
    assert client.post(ROOT + "/assessment", json=BODY).status_code == 502
    service.assert_called_once_with("check_recruiter_assessment_service", {})  # retain uncertain pending
    assert module._assessment_dispatch_limiter._in_flight == 0


def test_hunt_invalid_framework_releases_only_before_dispatch(api):
    _, client, provider, service, state = api
    state["reservation"]["competency_framework"] = {"competencies": []}
    assert client.post(ROOT + "/assessment", json=BODY).status_code == 502
    provider.assert_not_called()
    assert service.call_args.args[0] == "fail_hunt_assessment"


def test_hunt_retrieval_refuses_search_or_apply_sources_and_invalid_score(api):
    _, client, _, _, state = api
    state["record"]["assessment_result"]["competencies"][0]["evidence"][0]["source"] = "cv"
    assert client.get(ROOT + "/assessment").status_code == 502
    state["record"] = deepcopy(RECORD)
    state["record"]["overall_score"] = 80
    assert client.get(ROOT + "/assessment").status_code == 502


def test_isolated_runtime_rejects_remote_proxy_and_hosted_configuration(cloud_app, monkeypatch):
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
                "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID", "RENDER", "VERCEL", "K_SERVICE", "DYNO"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("RECRUITER_ASSESSMENT_DEV_ENABLED", "true")
    monkeypatch.setenv("ASSESSMENT_ISOLATED_LOCAL_ONLY", "true")
    monkeypatch.setenv("ASSESSMENT_LOCAL_SUPABASE_PORT", "55421")
    check = cloud_app.is_isolated_assessment_runtime
    assert check("http://127.0.0.1:55421", "http://localhost:3000")
    for bad in ("https://remote.example", "http://localhost:55421", "http://127.0.0.1:54321",
                "http://127.0.0.1:55421/path", "http://user@127.0.0.1:55421"):
        assert not check(bad, "http://localhost:3000")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example")
    assert not check("http://127.0.0.1:55421", "http://localhost:3000")
    monkeypatch.delenv("HTTP_PROXY")
    monkeypatch.setenv("RAILWAY_PROJECT_ID", "hosted")
    assert not check("http://127.0.0.1:55421", "http://localhost:3000")


def test_new_assessment_reads_and_overrides_fail_closed_on_remote(cloud_app, monkeypatch):
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "BASE", "https://remote.example")
    monkeypatch.setattr(cloud_app, "hunt_rpc", Mock())
    client = TestClient(cloud_app.app)
    assert client.get(ROOT + "/assessment").status_code == 503
    assert client.get(ROOT + "/assessment/history").status_code == 503
    assert client.post(ROOT + "/score-override", json={"assessment_id": REQUEST, "competency_name": "Python",
        "expected_score": 70, "expected_event_id": None, "new_score": 80, "reason": "Reviewed"}).status_code == 503
    apply = f"/clients/{CLIENT}/jobs/{JOB}/applications/{APPLICATION}/assessment"
    assert client.get(apply + "/history").status_code == 503
    assert client.get(apply + "/versions/" + REQUEST).status_code == 503
    cloud_app.hunt_rpc.assert_not_called()


def test_disabled_database_assessment_gate_maps_to_safe_503(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "request", lambda *a, **k: httpx.Response(503, json={"code": "PT503", "message": "private database detail"}))
    with pytest.raises(cloud_app.HTTPException) as err:
        cloud_app.cloud("POST", "/rest/v1/rpc/reserve_hunt_assessment", "fictional-token", json={})
    assert err.value.status_code == 503 and "private database detail" not in err.value.detail


@pytest.fixture
def apply_api(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app, "require_candidate_generation_privacy", lambda: None)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "require_recruiter_assessment_mode", lambda: "fictional-model")
    monkeypatch.setattr(cloud_app, "require_owned_application_job", lambda *a: ({}, "fictional-token"))
    monkeypatch.setattr(cloud_app, "verified_assessment_session_id", lambda *a: SESSION)
    monkeypatch.setattr(cloud_app, "candidate_service_headers", lambda: {"apikey": "sb_secret_fictional"})
    monkeypatch.setattr(cloud_app, "assessment_service_rpc", Mock(return_value=True))
    monkeypatch.setattr(cloud_app, "_assessment_dispatch_limiter", cloud_app._HuntProviderDispatchLimiter())
    context = {"application_id": APPLICATION, "job_id": JOB, "competency_revision": 1, "screening_revision": 1,
        "competency_framework": FRAMEWORK, "screening_questionnaire": {"questions": [{"competency_name": "Python",
        "question": "Describe a project", "evaluation_guidance": "Look for a concrete example"}]},
        "captured_at": "2026-12-23T10:00:00Z"}
    monkeypatch.setattr(cloud_app, "get_application_assessment_context", lambda *a, **kw: context)
    state = {"reservation": {"state": "created", "assessment_id": None}}
    cloud = Mock(side_effect=lambda *a, **kw: state["reservation"])
    monkeypatch.setattr(cloud_app, "cloud", cloud)
    impl = Mock(return_value={"assessment": {"assessment_id": REQUEST}})
    monkeypatch.setattr(cloud_app, "_create_application_assessment_impl", impl)
    monkeypatch.setattr(cloud_app, "get_application_assessment_version",
                        Mock(return_value={"assessment": {"assessment_id": REQUEST}}))
    failed = Mock()
    monkeypatch.setattr(cloud_app, "fail_assessment_request", failed)
    url = f"/clients/{CLIENT}/jobs/{JOB}/applications/{APPLICATION}/assessment/generate"
    return cloud_app, TestClient(cloud_app.app), impl, failed, state, url


def test_apply_reservation_retry_does_not_redispatch(apply_api):
    _, client, impl, failed, state, url = apply_api
    assert client.post(url, json={"request_id": REQUEST}).status_code == 201
    assert impl.call_count == 1
    state["reservation"] = {"state": "complete", "assessment_id": REQUEST}
    assert client.post(url, json={"request_id": REQUEST}).status_code == 201
    assert impl.call_count == 1
    failed.assert_not_called()


@pytest.mark.parametrize("state_value", ["pending", "failed"])
def test_apply_pending_or_failed_never_dispatches(apply_api, state_value):
    _, client, impl, failed, state, url = apply_api
    state["reservation"] = {"state": state_value, "assessment_id": None}
    response = client.post(url, json={"request_id": REQUEST})
    assert response.status_code == 409
    assert ("still pending" if state_value == "pending" else "failed before dispatch") in response.text
    impl.assert_not_called()
    failed.assert_not_called()


def test_apply_fails_only_when_provider_not_dispatched(apply_api):
    module, client, impl, failed, _, url = apply_api
    impl.side_effect = module.HTTPException(502, "pre-dispatch failure")
    assert client.post(url, json={"request_id": REQUEST}).status_code == 502
    assert failed.call_count == 1
    failed.reset_mock()
    def fail_after_dispatch(*args):
        args[-1]()
        raise module.HTTPException(503, "ambiguous provider result")
    impl.side_effect = fail_after_dispatch
    assert client.post(url, json={"request_id": str(uuid4())}).status_code == 503
    failed.assert_not_called()


def test_legacy_apply_retrieval_rejects_hunt_source(apply_api, monkeypatch):
    module, client, _, _, _, url = apply_api
    record = {"assessment_id": REQUEST, "application_id": APPLICATION, "job_id": JOB,
              "competency_revision": 1, "screening_revision": 1, "model_id": "fictional-model",
              "rubric_version": "v1", "assessment_result": deepcopy(RESULT), "overall_score": 70,
              "coverage": 100, "cv_text_available": True, "generated_by": OWNER,
              "generated_at": "2026-12-23T10:00:00Z"}
    monkeypatch.setattr(module, "cloud", Mock(return_value=[record]))
    assert client.get(url.removesuffix("/generate")).status_code == 502


@pytest.mark.parametrize("flag", ["RECRUITER_ASSESSMENT_DEV_ENABLED", "ASSESSMENT_ISOLATED_LOCAL_ONLY"])
def test_expanded_mode_blocks_legacy_demo_route_from_bypassing_quota(apply_api, monkeypatch, flag):
    module, client, impl, _, _, url = apply_api
    monkeypatch.setenv(flag, "true")
    legacy_guard = Mock(return_value="fictional-model")
    monkeypatch.setattr(module, "require_assessment_generation_mode", legacy_guard)
    assert client.post(url.removesuffix("/generate"), json={}).status_code == 503
    legacy_guard.assert_not_called()
    impl.assert_not_called()


@pytest.mark.parametrize("enabled,key", [("false", "sb_secret_fictional"), ("true", ""), ("true", "bad-key")])
@pytest.mark.parametrize("kind", ["hunt", "apply"])
def test_missing_or_malformed_service_config_never_reserves_or_dispatches(api, apply_api, monkeypatch, enabled, key, kind):
    if kind == "hunt":
        module, client, provider, service, _ = api
        url, body = ROOT + "/assessment", BODY
    else:
        module, client, provider, _, _, url = apply_api
        service = None
        body = {"request_id": REQUEST}
    monkeypatch.setattr(module, "candidate_service_headers", real_candidate_service_headers)
    monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", enabled)
    monkeypatch.setenv("SUPABASE_CANDIDATE_SERVICE_KEY", key)
    cloud = Mock()
    monkeypatch.setattr(module, "cloud", cloud)
    assert client.post(url, json=body).status_code == 503
    cloud.assert_not_called()
    provider.assert_not_called()
    if service is not None:
        service.assert_not_called()


@pytest.mark.parametrize("preflight", [False, None, 1, "true", {}, 401, 403, 503])
@pytest.mark.parametrize("kind", ["hunt", "apply"])
def test_service_grant_preflight_fails_closed_before_reservation(api, apply_api, monkeypatch, preflight, kind):
    if kind == "hunt":
        module, client, provider, _, _ = api
        url, body = ROOT + "/assessment", BODY
    else:
        module, client, provider, _, _, url = apply_api
        body = {"request_id": REQUEST}
    def check(name, payload):
        assert name == "check_recruiter_assessment_service" and payload == {}
        if type(preflight) is int and preflight in (401, 403, 503):
            raise module.HTTPException(preflight, "private upstream error")
        return preflight
    monkeypatch.setattr(module, "assessment_service_rpc", check)
    cloud = Mock()
    monkeypatch.setattr(module, "cloud", cloud)
    response = client.post(url, json=body)
    assert response.status_code == 503 and "private upstream error" not in response.text
    cloud.assert_not_called()
    provider.assert_not_called()


@pytest.mark.parametrize("status,payload,allowed", [(200, True, True), (200, 1, False), (200, {}, False),
                                                     (401, {"code": "PT401"}, False),
                                                     (403, {"message": "denied"}, False),
                                                     (503, {"code": "PT503"}, False)])
def test_service_grant_preflight_uses_private_transport(cloud_app, monkeypatch, status, payload, allowed):
    monkeypatch.setattr(cloud_app, "candidate_service_headers", lambda: {"apikey": "sb_secret_fictional"})
    transport = Mock(return_value=httpx.Response(status, json=payload))
    monkeypatch.setattr(cloud_app.httpx, "request", transport)
    if allowed:
        cloud_app.require_assessment_service_ready()
    else:
        with pytest.raises(cloud_app.HTTPException) as err:
            cloud_app.require_assessment_service_ready()
        assert err.value.status_code == 503
    assert transport.call_args.args == ("POST", cloud_app.BASE + "/rest/v1/rpc/check_recruiter_assessment_service")
    assert transport.call_args.kwargs["follow_redirects"] is False
    assert transport.call_args.kwargs["trust_env"] is False
