"""Single-candidate provider safety stop; fictional data and no network.

This tests a hard stop, not a claim that arbitrary text can be anonymized.
Existing provider parsing tests explicitly replace the stop only under mocks.
"""
from unittest.mock import Mock
from uuid import uuid4
from pathlib import Path
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import candidate_assessment_generator as apply_generator
import hunt_assessment as hunt_generator
from candidate_applications import CandidateAnswer
from candidate_assessment_generator import CandidateAssessmentGenerationError
from competency_framework import CompetencyFramework
from screening_questionnaire import ScreeningQuestionnaire


FICTIONAL_INPUTS = [
    "Fictional Alex Example; alex@example.test; age 42",
    "Fictional phone +1 555 010 0199; date of birth 1990-01-02",
    "Fictional nationality, faith and marital status",
    "Fictional A\u200blex and separated identifying fragments",
    "Built a fictional data pipeline",
]


def configured(monkeypatch):
    monkeypatch.setenv("CANDIDATE_ASSESSMENT_AI_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "fictional-test-key")
    monkeypatch.setenv("OPENAI_MODEL", "fictional-test-model")
    # Enabling existing local-development switches must not bypass the stop.
    monkeypatch.setenv("RECRUITER_ASSESSMENT_DEV_ENABLED", "true")
    monkeypatch.setenv("ASSESSMENT_ISOLATED_LOCAL_ONLY", "true")
    monkeypatch.setenv("ASSESSMENT_LOCAL_SUPABASE_PORT", "55421")


def framework(description="Fictional role competency", name="Python"):
    return CompetencyFramework.model_validate({"competencies": [
        {"name": name, "description": description, "weight": 100}]})


@pytest.mark.parametrize("text", FICTIONAL_INPUTS)
@pytest.mark.parametrize("field", ["cv", "answer", "question", "guidance", "framework", "competency_name"])
def test_apply_generator_never_constructs_provider_for_any_free_text(monkeypatch, text, field):
    configured(monkeypatch)
    provider = Mock(side_effect=AssertionError("Provider construction is forbidden."))
    monkeypatch.setattr(apply_generator, "OpenAI", provider)
    competency = framework(text if field == "framework" else "Fictional role competency",
                           text if field == "competency_name" else "Python")
    questionnaire = ScreeningQuestionnaire.model_validate({"questions": [{
        "competency_name": text if field == "competency_name" else "Python",
        "question": text if field == "question" else "Describe a fictional project.",
        "evaluation_guidance": text if field == "guidance" else "Look for a concrete example.",
    }]})
    answer = CandidateAnswer.model_validate({"question_id": 1,
        "answer": text if field == "answer" else "Built a fictional project."})
    with pytest.raises(CandidateAssessmentGenerationError, match="privacy safeguards"):
        apply_generator.generate_candidate_assessment(competency, questionnaire, [answer], text if field == "cv" else None)
    provider.assert_not_called()


@pytest.mark.parametrize("text", FICTIONAL_INPUTS)
@pytest.mark.parametrize("field", ["evidence", "framework", "competency_name"])
def test_hunt_generator_never_constructs_provider_for_any_free_text(monkeypatch, text, field):
    configured(monkeypatch)
    provider = Mock(side_effect=AssertionError("Provider construction is forbidden."))
    monkeypatch.setattr(hunt_generator, "OpenAI", provider)
    with pytest.raises(CandidateAssessmentGenerationError, match="privacy safeguards"):
        hunt_generator.generate_hunt_assessment(
            framework(text if field == "framework" else "Fictional role competency",
                      text if field == "competency_name" else "Python"),
            text if field == "evidence" else "Built a fictional project.")
    provider.assert_not_called()


@pytest.mark.parametrize("route", ["legacy_apply", "recruiter_apply", "hunt"])
def test_public_generation_routes_stop_before_reservation_or_source_access(cloud_app, monkeypatch, route, caplog):
    configured(monkeypatch)
    owner, client_id, job, candidate, request_id = (str(uuid4()) for _ in range(5))
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (owner, "fictional-token"))
    monkeypatch.setattr(cloud_app, "BASE", "http://127.0.0.1:54321")
    monkeypatch.setenv("CANDIDATE_ASSESSMENT_DEMO_APPLICATION_ID", candidate)
    # The legacy route is deliberately incompatible with expanded mode, so
    # configure its own valid demo mode while retaining all provider flags.
    if route == "legacy_apply":
        monkeypatch.delenv("RECRUITER_ASSESSMENT_DEV_ENABLED", raising=False)
        monkeypatch.delenv("ASSESSMENT_ISOLATED_LOCAL_ONLY", raising=False)

    names = ("cloud", "assessment_service_rpc", "download_candidate_cv", "extract_candidate_cv_text",
             "generate_candidate_assessment", "generate_hunt_assessment", "fail_assessment_request",
             "require_owned_application_job", "require_hunt_job")
    spies = {}
    for name in names:
        spies[name] = Mock(side_effect=AssertionError("Source, reservation and dispatch must not be reached."))
        monkeypatch.setattr(cloud_app, name, spies[name])
    base = f"/clients/{client_id}/jobs/{job}"
    if route == "legacy_apply":
        path, body = f"{base}/applications/{candidate}/assessment", {}
    elif route == "recruiter_apply":
        path, body = f"{base}/applications/{candidate}/assessment/generate", {"request_id": request_id}
    else:
        path = f"{base}/hunt/candidates/{candidate}/assessment"
        body = {"request_id": request_id, "evidence_text": FICTIONAL_INPUTS[0],
                "evidence_attested": True, "not_search_snippet": True}
    with TestClient(cloud_app.app) as client:
        result = client.post(path, json=body)
    assert result.status_code == 503
    assert "privacy safeguards" in result.json()["detail"]
    assert FICTIONAL_INPUTS[0] not in result.text
    assert FICTIONAL_INPUTS[0] not in caplog.text
    for spy in spies.values():
        spy.assert_not_called()


def test_internal_apply_path_stops_before_dispatch_callback(cloud_app, monkeypatch):
    configured(monkeypatch)
    callback = Mock(side_effect=AssertionError("Dispatch callback must not run."))
    source = Mock(side_effect=AssertionError("Candidate source must not be read."))
    monkeypatch.setattr(cloud_app, "require_owned_application_job", source)
    with pytest.raises(cloud_app.HTTPException) as exc:
        cloud_app._create_application_assessment_impl(uuid4(), uuid4(), uuid4(), None,
            (str(uuid4()), "fictional-token"), "fictional-model", uuid4(), callback)
    assert exc.value.status_code == 503
    source.assert_not_called()
    callback.assert_not_called()
