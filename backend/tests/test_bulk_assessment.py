"""Fictional bulk fixtures; all network and provider behavior is mocked."""
from copy import deepcopy
import asyncio
import sys
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import Response
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bulk_assessment_worker as worker
import candidate_assessment_generator
import hunt_assessment


OWNER, CLIENT, JOB, CANDIDATE, BATCH, ITEM, SESSION, CLAIM = [str(uuid4()) for _ in range(8)]
FRAMEWORK = {"competencies": [{"name": "Python", "description": "Fictional work", "weight": 100}]}
TEXT = "Built a fictional Python data pipeline."
DRAFT = {"competencies": [{"competency_name": "Python", "score": 70,
    "evidence_ids": ["RECRUITER_001"], "rationale": "Fictional evidence.", "missing_evidence": []}]}
RESULT = {"competencies": [{"competency_name": "Python", "score": 70,
    "evidence": [{"source": "recruiter_submitted_unverified", "question_id": None, "quote": TEXT}],
    "rationale": "Fictional evidence.", "missing_evidence": []}]}
APPLY_RESULT = {"competencies": [{"competency_name": "Python", "score": 70,
    "evidence": [{"source": "screening", "question_id": 1, "quote": TEXT}],
    "rationale": "Fictional evidence.", "missing_evidence": []}]}


@pytest.fixture(autouse=True)
def enable_fictional_hunt(monkeypatch):
    monkeypatch.setenv("HUNT_ENABLED", "true")


def hunt_claim():
    return {"item_id": ITEM, "claim_token": CLAIM, "kind": "hunt", "candidate_id": CANDIDATE,
            "client_id": CLIENT, "job_id": JOB, "actor_id": OWNER, "session_id": SESSION,
            "fixture": {"source_snapshot": {"id": CANDIDATE},
                        "context_snapshot": {"competency_framework": FRAMEWORK, "competency_revision": 1},
                        "mock_draft": DRAFT, "expected_result": RESULT, "evidence_text": TEXT}}


def reservation(claim):
    return {key: claim[key] for key in ("item_id", "kind", "candidate_id", "client_id", "job_id", "actor_id", "session_id")} | {
        "competency_revision": 1, "screening_revision": None,
        "competency_framework": FRAMEWORK, "source_snapshot": claim["fixture"]["source_snapshot"],
        "context_snapshot": claim["fixture"]["context_snapshot"], "mock_draft": claim["fixture"]["mock_draft"],
        "evidence_text": claim["fixture"]["evidence_text"]}


def test_fictional_hunt_materializes_only_existing_evidence_and_never_calls_provider(monkeypatch):
    blocked = Mock(side_effect=AssertionError("provider must never be called"))
    monkeypatch.setattr(candidate_assessment_generator, "OpenAI", blocked)
    monkeypatch.setattr(hunt_assessment, "OpenAI", blocked)
    claim = hunt_claim()
    result, weighted = worker.build_fixture_result(claim)
    assert weighted == {"score": 70.0, "coverage": 100.0}
    assert result.competencies[0].evidence[0].quote == TEXT
    bad = deepcopy(claim)
    bad["fixture"]["mock_draft"]["competencies"][0]["evidence_ids"] = ["RECRUITER_999"]
    with pytest.raises(ValueError):
        worker.build_fixture_result(bad)
    blocked.assert_not_called()


def test_fixture_result_cannot_be_swapped_between_candidates():
    claim = hunt_claim()
    claim["fixture"]["expected_result"] = deepcopy(RESULT)
    claim["fixture"]["expected_result"]["competencies"][0]["score"] = 99
    with pytest.raises(ValueError, match="registered fixture"):
        worker.build_fixture_result(claim)


def test_fictional_apply_uses_screening_question_attribution():
    claim = hunt_claim()
    claim["kind"] = "apply"
    claim["fixture"] = {
        "context_snapshot": {"competency_revision": 1, "competency_framework": FRAMEWORK, "screening_questionnaire": {"questions": [
            {"competency_name": "Python", "question": "What did you build?", "evaluation_guidance": "Review evidence."}]}},
        "source_snapshot": {"answers": [{"question_id": 1, "answer": TEXT}]},
        "expected_result": APPLY_RESULT,
        "mock_draft": {"competencies": [{"competency_name": "Python", "score": 70,
            "evidence_ids": ["Q01_001"], "rationale": "Fictional evidence.", "missing_evidence": []}]}}
    result, _ = worker.build_fixture_result(claim)
    assert result.competencies[0].evidence[0].source == "screening"
    assert result.competencies[0].evidence[0].question_id == 1
    claim["fixture"]["mock_draft"]["competencies"][0]["evidence_ids"] = ["CV_001"]
    with pytest.raises(ValueError):
        worker.build_fixture_result(claim)


def test_hunt_worker_saves_mock_marker_and_fenced_result(monkeypatch):
    claim = hunt_claim()
    result, _ = worker.build_fixture_result(claim)
    calls = []
    def fake_rpc(name, payload):
        calls.append((name, payload))
        if name == "dispatch_bulk_assessment":
            return reservation(claim)
        if name == "finalize_hunt_assessment":
            assert payload["p_model_id"] == "fictional-mock-only"
            return {"id": ITEM, "model_id": worker.MODEL, "assessment_result": result.model_dump(mode="json"),
                    "overall_score": 70, "coverage": 100}
        assert name == "finish_bulk_assessment" and payload["p_outcome"] == "completed"
        return True
    monkeypatch.setattr(worker, "rpc", fake_rpc)
    worker.process_claim(claim)
    assert [name for name, _ in calls] == ["dispatch_bulk_assessment", "finalize_hunt_assessment", "finish_bulk_assessment"]


@pytest.mark.parametrize("status,expected", [(429, "release_bulk_assessment_claim"),
                                             (409, "finish_bulk_assessment"), (503, None)])
def test_worker_only_releases_proven_unstarted_or_quota_limited_claim(monkeypatch, status, expected):
    calls = []
    def fake_rpc(name, payload):
        calls.append(name)
        if name == "dispatch_bulk_assessment":
            raise worker.WorkerRPCError(status)
        return True
    monkeypatch.setattr(worker, "rpc", fake_rpc)
    worker.process_claim(hunt_claim())
    assert calls == ["dispatch_bulk_assessment"] + ([expected] if expected else [])


def test_worker_does_not_dispatch_when_hunt_disabled(monkeypatch):
    monkeypatch.setenv("HUNT_ENABLED", "false")
    mock = Mock(return_value=True)
    monkeypatch.setattr(worker, "rpc", mock)
    assert worker.process_claim(hunt_claim()) == "throttled"
    assert mock.call_args.args[0] == "release_bulk_assessment_claim"


def test_apply_changed_cv_after_dispatch_is_never_saved(monkeypatch):
    claim = hunt_claim()
    claim["kind"] = "apply"
    claim["fixture"] = {"source_snapshot": {"answers": [{"question_id": 1, "answer": TEXT}]},
        "context_snapshot": {"competency_revision": 1, "competency_framework": FRAMEWORK, "screening_questionnaire": {"questions": [
            {"competency_name": "Python", "question": "What did you build?", "evaluation_guidance": "Review evidence."}]}},
        "expected_result": APPLY_RESULT,
        "mock_draft": {"competencies": [{"competency_name": "Python", "score": 70, "evidence_ids": ["Q01_001"],
                                         "rationale": "Fictional evidence.", "missing_evidence": []}]}, "evidence_text": None}
    downloads = iter([(b"first", None), (b"changed", None)])
    monkeypatch.setattr(worker, "_download_fixture_cv", lambda _: next(downloads))
    calls = []
    def fake_rpc(name, payload):
        calls.append(name)
        return reservation(claim)
    monkeypatch.setattr(worker, "rpc", fake_rpc)
    worker.process_claim(claim)
    assert calls == ["dispatch_bulk_assessment"]


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "require_isolated_recruiter_assessment_access", lambda: None)
    monkeypatch.setenv("BULK_ASSESSMENT_FIXTURES_ENABLED", "true")
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setattr(cloud_app, "require_owned_application_job", lambda *args: ({}, "fictional-token"))
    item = {"id": ITEM, "kind": "hunt", "candidate_id": CANDIDATE, "state": "pending", "started": False, "assessment_id": None}
    job = {"id": BATCH, "state": "pending", "items": [item]}
    remote = Mock(return_value=job)
    monkeypatch.setattr(cloud_app, "cloud", remote)
    return cloud_app, remote


def test_bulk_api_validates_selections_and_idempotent_id(api):
    module, remote = api
    selection = {"kind": "hunt", "candidate_id": CANDIDATE}
    data = module.BulkCreate.model_validate({"batch_id": BATCH, "items": [selection]})
    job = module.create_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), data, Response(), (OWNER, "fictional-token"))
    assert str(job.id) == BATCH
    assert remote.call_args.kwargs["json"]["p_batch_id"] == BATCH
    with pytest.raises(ValidationError):
        module.BulkCreate.model_validate({"batch_id": BATCH, "items": [selection, selection]})
    with pytest.raises(ValidationError):
        module.BulkCreate.model_validate({"batch_id": BATCH, "items": [selection], "fixture": "fake"})


def test_bulk_default_off_and_isolated_guard(api, monkeypatch):
    module, remote = api
    monkeypatch.delenv("BULK_ASSESSMENT_FIXTURES_ENABLED")
    with pytest.raises(module.HTTPException) as err:
        module.get_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), module.UUID(BATCH), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 503
    remote.assert_not_called()
    monkeypatch.setenv("BULK_ASSESSMENT_FIXTURES_ENABLED", "true")
    monkeypatch.setattr(module, "require_isolated_recruiter_assessment_access", Mock(side_effect=module.HTTPException(503)))
    with pytest.raises(module.HTTPException) as err:
        module.get_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), module.UUID(BATCH), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 503
    remote.assert_not_called()


def test_hunt_disabled_cancel_never_sends_mutation(api, monkeypatch):
    module, remote = api
    monkeypatch.setenv("HUNT_ENABLED", "false")
    with pytest.raises(module.HTTPException) as err:
        module.cancel_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), module.UUID(BATCH), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 503
    assert remote.call_count == 1 and remote.call_args.args[1].endswith("/get_bulk_assessment")


def test_hunt_disabled_reconcile_never_mutates_existing_job(api, monkeypatch):
    module, remote = api
    monkeypatch.setenv("HUNT_ENABLED", "false")
    with pytest.raises(module.HTTPException) as err:
        module.reconcile_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), module.UUID(BATCH), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 503
    assert remote.call_count == 1 and remote.call_args.args[1].endswith("/get_bulk_assessment")


def test_reconcile_uses_atomic_tombstone_after_absent_read(api):
    module, remote = api
    remote.side_effect = [module.HTTPException(404), {"id": BATCH, "state": "cancelled", "items": []}]
    result = module.reconcile_bulk_assessment(module.UUID(CLIENT), module.UUID(JOB), module.UUID(BATCH), Response(), (OWNER, "fictional-token"))
    assert result.state == "cancelled" and result.items == []
    assert remote.call_args.args[1].endswith("/reconcile_bulk_assessment")


def test_bulk_status_response_rejects_misleading_progress(api):
    module, remote = api
    valid = remote.return_value
    for changed in ({"state": "completed"}, {"state": "cancelled"}):
        with pytest.raises(ValidationError):
            module.BulkJob.model_validate({**valid, **changed})
    item = deepcopy(valid["items"][0])
    item.update(state="completed", started=True, assessment_id=str(uuid4()))
    with pytest.raises(ValidationError):
        module.BulkJob.model_validate({**valid, "state": "completed", "items": [item]})


@pytest.mark.parametrize("suffix,limit", [("", 65536), (f"/{BATCH}/cancel", 8192), (f"/{BATCH}/reconcile", 8192)])
def test_bulk_streaming_body_limit_handles_chunked_input(api, suffix, limit):
    module, _ = api
    called, sent = [], []
    async def downstream(scope, receive, send):
        called.append(True)
    messages = iter([{"type": "http.request", "body": b"a" * limit, "more_body": True},
                     {"type": "http.request", "body": b"x", "more_body": False}])
    async def receive():
        return next(messages)
    async def send(value):
        sent.append(value)
    scope = {"type": "http", "method": "POST", "path": f"/clients/{CLIENT}/jobs/{JOB}/bulk-assessments" + suffix}
    asyncio.run(module.HuntSearchBodyLimitMiddleware(downstream)(scope, receive, send))
    assert not called
    assert sent[0]["status"] == 413
