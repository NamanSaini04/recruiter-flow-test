"""Fictional interviews; no calendar, video, transcript or AI provider calls."""
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from interviews import InterviewCreate, InterviewRecord, InterviewUpdate

OWNER, OTHER, CLIENT, JOB, CANDIDATE, INTERVIEW, QUESTION, REQUEST = [str(uuid4()) for _ in range(8)]
START = "2026-12-29T10:00:00Z"
STAMP = "2026-12-24T10:00:00Z"
FRAMEWORK = {"competencies": [{"name": "Analysis", "description": "Fictional criterion", "weight": 100}]}
QUESTIONS = [{"id": QUESTION, "competency_name": "Analysis", "question": "Describe a fictional example."}]
ANSWERS = [{"question_id": QUESTION, "answer": "Fictional answer."}]
EVALUATIONS = [{"competency_name": "Analysis", "rating": 70, "evidence": "Fictional interview example.", "note": "Recruiter-entered note."}]


def initial(**changes):
    return {"id": INTERVIEW, "candidate_kind": "apply", "candidate_id": CANDIDATE, "status": "scheduled", "revision": 1,
            "scheduled_at": START, "duration_minutes": 30, "interviewer_name": "Fictional interviewer", "notes": "",
            "questions": deepcopy(QUESTIONS), "answers": [], "evaluations": [], "framework_revision": 2,
            "framework": deepcopy(FRAMEWORK), "framework_approved_at": STAMP, "framework_approved_by": OWNER,
            "created_by": OWNER, "created_at": STAMP, "updated_by": OWNER, "updated_at": STAMP, **changes}


def create(**changes):
    return {"interview_id": INTERVIEW, "candidate_kind": "apply", "candidate_id": CANDIDATE,
            "expected_framework_revision": 2, "scheduled_at": START, "duration_minutes": 30,
            "interviewer_name": "Fictional interviewer", "questions": deepcopy(QUESTIONS), **changes}


def update(**changes):
    return {"request_id": REQUEST, "expected_revision": 1, "status": "completed", "scheduled_at": START,
            "duration_minutes": 30, "interviewer_name": "Fictional interviewer", "notes": "Fictional notes.",
            "answers": deepcopy(ANSWERS), "evaluations": deepcopy(EVALUATIONS), **changes}


def completed(**changes):
    return initial(status="completed", revision=2, notes="Fictional notes.", answers=deepcopy(ANSWERS),
                   evaluations=deepcopy(EVALUATIONS), updated_at="2026-12-24T11:00:00Z", **changes)


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app, "require_interview_mode", lambda: None)
    monkeypatch.setattr(cloud_app, "require_owned_application_job", lambda *args: ({}, "fictional-token"))
    monkeypatch.setenv("HUNT_ENABLED", "true")
    return cloud_app


def test_input_requires_explicit_timezone_visible_text_and_unique_guide():
    assert InterviewCreate.model_validate(create()).expected_framework_revision == 2
    assert InterviewCreate.model_validate(create(scheduled_at="2026-12-29T10:00:00+14:00"))
    for changes in ({"scheduled_at": "2026-12-29T10:00:00"}, {"scheduled_at": "2026-12-29T10:00:00-00:00"}, {"scheduled_at": 1798538400},
                    {"scheduled_at": "2026-12-29T10:00:00+14:01"}, {"scheduled_at": "2026-12-29T10:00:00.1234567Z"},
                    {"interviewer_name": " \u200b "}, {"duration_minutes": True},
                    {"questions": QUESTIONS * 2}):
        with pytest.raises(ValidationError): InterviewCreate.model_validate(create(**changes))
    data = update(); data["evaluations"][0]["evidence"] = " \u00a0 "
    with pytest.raises(ValidationError): InterviewUpdate.model_validate(data)
    data = update(); data["evaluations"][0]["rating"] = True
    with pytest.raises(ValidationError): InterviewUpdate.model_validate(data)


def test_captured_guide_and_human_evaluation_are_validated_without_fabricating_scores():
    record = InterviewRecord.model_validate(completed())
    assert record.evaluations[0].rating == 70 and record.framework.competencies[0].weight == 100
    assert "overall_score" not in record.model_dump(mode="json")
    for raw in (initial(framework_approved_by=OTHER), initial(questions=[]),
                initial(answers=[{"question_id": OTHER, "answer": "Fictional."}]),
                initial(evaluations=[{"competency_name": "Unknown", "rating": None, "evidence": "", "note": ""}])):
        with pytest.raises(ValidationError): InterviewRecord.model_validate(raw)
    missing = initial(evaluations=[{"competency_name": "Analysis", "rating": None, "evidence": "", "note": ""}])
    assert InterviewRecord.model_validate(missing).evaluations[0].rating is None


def test_feature_off_by_default_and_static_integrations_no_store(cloud_app, monkeypatch):
    monkeypatch.delenv("INTERVIEW_DEV_ENABLED", raising=False)
    monkeypatch.setattr(cloud_app, "require_isolated_recruiter_assessment_access", lambda: None)
    with pytest.raises(HTTPException) as err: cloud_app.require_interview_mode()
    assert err.value.status_code == 503
    monkeypatch.setenv("INTERVIEW_DEV_ENABLED", "true")
    monkeypatch.setattr(cloud_app, "require_owned_application_job", lambda *args: ({}, "fictional-token"))
    response = Response()
    result = cloud_app.interview_integration_capabilities(cloud_app.UUID(CLIENT), cloud_app.UUID(JOB), response, (OWNER, "fictional-token"))
    assert result["mode"] == "fictional_demonstration_only" and all(result[x]["state"] == "not_connected" for x in ("calendar", "video", "transcript"))
    assert response.headers["cache-control"] == "no-store"


def test_create_binds_owner_candidate_approved_revision_and_supports_identical_retry(api, monkeypatch):
    remote = Mock(return_value=initial()); monkeypatch.setattr(api, "interview_rpc", remote)
    response = Response(); data = InterviewCreate.model_validate(create())
    record = api.create_interview(api.UUID(CLIENT), api.UUID(JOB), data, response, (OWNER, "fictional-token"))
    assert str(record.id) == INTERVIEW and record.framework_approved_by == api.UUID(OWNER)
    assert remote.call_args.args[0] == "create_interview"
    assert remote.call_args.args[4]["p_expected_competency_revision"] == 2
    assert response.headers["cache-control"] == "no-store"
    remote.return_value = completed()
    assert api.create_interview(api.UUID(CLIENT), api.UUID(JOB), data, Response(), (OWNER, "fictional-token")).revision == 2
    remote.return_value = initial(candidate_id=OTHER)
    with pytest.raises(HTTPException) as err: api.create_interview(api.UUID(CLIENT), api.UUID(JOB), data, Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 502


def test_list_scopes_each_candidate_and_preserves_incomplete_evaluations(api, monkeypatch):
    raw = {"interviews": [initial()], "has_more": False}
    monkeypatch.setattr(api, "interview_rpc", lambda *args: raw)
    response = Response(); result = api.list_interviews(api.UUID(CLIENT), api.UUID(JOB), response, "apply", api.UUID(CANDIDATE), 0, (OWNER, "fictional-token"))
    assert result["interviews"][0].evaluations == [] and response.headers["cache-control"] == "no-store"
    raw["interviews"][0]["candidate_id"] = OTHER
    with pytest.raises(HTTPException) as err: api.list_interviews(api.UUID(CLIENT), api.UUID(JOB), Response(), "apply", api.UUID(CANDIDATE), 0, (OWNER, "fictional-token"))
    assert err.value.status_code == 502


def test_update_binds_immutable_guide_and_forwards_human_evidence(api, monkeypatch):
    calls = []
    def rpc(name, client, job, user, values):
        calls.append((name, values))
        return initial() if name == "get_interview" else completed()
    monkeypatch.setattr(api, "interview_rpc", rpc)
    response = Response()
    result = api.update_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), InterviewUpdate.model_validate(update()), response, (OWNER, "fictional-token"))
    assert result.revision == 2 and result.evaluations[0].evidence == EVALUATIONS[0]["evidence"]
    assert [name for name, _ in calls] == ["get_interview", "update_interview"]
    assert calls[-1][1]["p_request_id"] == REQUEST and calls[-1][1]["p_evaluations"] == EVALUATIONS
    assert response.headers["cache-control"] == "no-store"
    bad = update(answers=[{"question_id": OTHER, "answer": "Fictional."}]); calls.clear()
    with pytest.raises(HTTPException) as err: api.update_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), InterviewUpdate.model_validate(bad), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 422 and [name for name, _ in calls] == ["get_interview"]


def test_hunt_gate_is_checked_before_update_mutation(api, monkeypatch):
    monkeypatch.setenv("HUNT_ENABLED", "false")
    calls = []
    def rpc(name, *args): calls.append(name); return initial(candidate_kind="hunt")
    monkeypatch.setattr(api, "interview_rpc", rpc)
    with pytest.raises(HTTPException) as err: api.update_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), InterviewUpdate.model_validate(update()), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 503 and calls == ["get_interview"]


def test_history_rejects_changed_guide_and_preserves_versioned_human_records(api, monkeypatch):
    history = {"interview": completed(), "versions": [
        {"revision": 2, "action": "updated", "actor_id": OWNER, "created_at": "2026-12-24T11:00:00Z", "record": completed()},
        {"revision": 1, "action": "created", "actor_id": OWNER, "created_at": STAMP, "record": initial()}], "has_more": False}
    monkeypatch.setattr(api, "interview_rpc", lambda *args: history)
    result = api.get_interview_history(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), Response(), 0, (OWNER, "fictional-token"))
    assert [v["revision"] for v in result["versions"]] == [2, 1]
    assert result["versions"][0]["record"].evaluations[0].rating == 70
    history["versions"][1]["record"]["questions"][0]["question"] = "Different fictional guide."
    with pytest.raises(HTTPException) as err: api.get_interview_history(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), Response(), 0, (OWNER, "fictional-token"))
    assert err.value.status_code == 502


def test_chunked_interview_body_limit_is_enforced_before_route(api):
    async def run():
        messages = iter([{"type": "http.request", "body": b"x" * 70000, "more_body": True},
                         {"type": "http.request", "body": b"x" * 70000, "more_body": False}])
        sent = []
        async def receive(): return next(messages)
        async def send(msg): sent.append(msg)
        async def downstream(*args): raise AssertionError("Oversized request reached route")
        scope = {"type": "http", "method": "POST", "path": f"/clients/{CLIENT}/jobs/{JOB}/interviews/{INTERVIEW}/update"}
        await api.HuntSearchBodyLimitMiddleware(downstream)(scope, receive, send)
        return sent
    assert asyncio.run(run())[0]["status"] == 413


def test_update_replay_accepts_confirmed_original_version_when_current_is_newer(api, monkeypatch):
    current = completed(); current["revision"] = 3; current["notes"] = "A later fictional correction."
    calls = []
    def rpc(name, client, job, user, values):
        calls.append((name, values))
        return current if name == "get_interview" else completed()
    monkeypatch.setattr(api, "interview_rpc", rpc)
    result = api.update_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), InterviewUpdate.model_validate(update()), Response(), (OWNER, "fictional-token"))
    assert result.revision == 2
    assert [name for name, _ in calls] == ["get_interview", "update_interview"]
    assert calls[-1][1]["p_request_id"] == REQUEST


def test_update_conflict_propagates_and_foreign_owner_never_receives_data(api, monkeypatch):
    def rpc(name, *args):
        if name == "get_interview": return initial()
        raise HTTPException(409, "Interview changed; reload.")
    monkeypatch.setattr(api, "interview_rpc", rpc)
    with pytest.raises(HTTPException) as err:
        api.update_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), InterviewUpdate.model_validate(update()), Response(), (OWNER, "fictional-token"))
    assert err.value.status_code == 409
    with pytest.raises(HTTPException) as err:
        api.get_interview(api.UUID(CLIENT), api.UUID(JOB), api.UUID(INTERVIEW), Response(), (OTHER, "fictional-token"))
    assert err.value.status_code == 502


def test_wrong_timezone_and_untrusted_actor_are_rejected():
    with pytest.raises(ValidationError): InterviewUpdate.model_validate(update(scheduled_at="2026-12-29T10:00:00"))
    with pytest.raises(ValidationError): InterviewRecord.model_validate(initial(framework_approved_by=OTHER))
