"""Offline API contracts; SQL transaction and tenant checks have separate PostgreSQL tests."""
from copy import deepcopy
from unittest.mock import Mock
from uuid import uuid4
from uuid import UUID
from types import SimpleNamespace
import httpx
import pytest
from fastapi.testclient import TestClient

CLIENT, JOB, APP, OWNER, ASSESSMENT = [str(uuid4()) for _ in range(5)]
ROOT = f"/clients/{CLIENT}/jobs/{JOB}/applications/{APP}"
TOKEN = "fictional-recruiter-token"
REVIEW = {"application_id": APP, "job_id": JOB, "stage": "Screening", "assessment_id": ASSESSMENT,
          "overrides": [{"competency_name": "Python", "score": 70, "event_id": 1}],
          "events": [{"id": 1, "action": "score_override", "assessment_id": ASSESSMENT,
                      "competency_name": "Python", "previous_value": 80, "updated_value": 70,
                      "reason": "Reviewed evidence", "actor_id": OWNER, "created_at": "2026-12-23T10:00:00Z"}],
          "has_more": False}


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, TOKEN))
    owned = Mock(return_value=({}, TOKEN))
    monkeypatch.setattr(cloud_app, "require_owned_application_job", owned)
    rpc = Mock(return_value=deepcopy(REVIEW))
    monkeypatch.setattr(cloud_app, "cloud", rpc)
    assessment = SimpleNamespace(assessment_id=UUID(ASSESSMENT), assessment_result=SimpleNamespace(
        competencies=[SimpleNamespace(competency_name="Python", score=80)]))
    framework = SimpleNamespace(competencies=[SimpleNamespace(name="Python", weight=100)])
    monkeypatch.setattr(cloud_app, "get_latest_application_assessment", Mock(return_value={"assessment": assessment}))
    monkeypatch.setattr(cloud_app, "get_application_assessment_context", Mock(return_value=SimpleNamespace(competency_framework=framework)))
    return cloud_app, TestClient(cloud_app.app), owned, rpc


def test_review_is_authenticated_scoped_and_uncached(api):
    _, c, owned, rpc = api
    response = c.get(ROOT + "/review?offset=50")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["events"][0]["actor_id"] == OWNER
    assert response.json()["adjusted_overall_score"] == 70
    assert response.json()["adjusted_coverage"] == 100
    assert str(owned.call_args.args[0]) == CLIENT and str(owned.call_args.args[1]) == JOB
    assert rpc.call_args.args == ("POST", "/rest/v1/rpc/get_candidate_review", TOKEN)
    assert rpc.call_args.kwargs["json"] == {"p_client_id": CLIENT, "p_job_id": JOB, "p_application_id": APP, "p_offset": 50}


def test_missing_session_is_rejected_before_review_lookup(api):
    module, c, _, rpc = api
    module.app.dependency_overrides.clear()
    assert c.get(ROOT + "/review").status_code == 401
    rpc.assert_not_called()


@pytest.mark.parametrize("body", [
    {"expected_stage": "Applied", "new_stage": "Screening", "reason": "   "},
    {"expected_stage": "Bogus", "new_stage": "Screening", "reason": "reason"},
    {"expected_stage": "Applied", "new_stage": "Screening", "reason": "reason", "actor_id": OWNER},
])
def test_invalid_stage_request_does_not_reach_rpc(api, body):
    _, c, _, rpc = api
    assert c.post(ROOT + "/stage", json=body).status_code == 422
    rpc.assert_not_called()


def test_stage_change_forwards_expected_value_and_reason(api):
    _, c, _, rpc = api
    rpc.return_value = {"stage": "Under Review", "event_id": 2}
    r = c.post(ROOT + "/stage", json={"expected_stage": "Screening", "new_stage": "Under Review", "reason": "  Interview scheduled  "})
    assert r.status_code == 200 and r.json()["stage"] == "Under Review"
    assert rpc.call_args.kwargs["json"]["p_expected_stage"] == "Screening"
    assert rpc.call_args.kwargs["json"]["p_reason"] == "Interview scheduled"
    assert "p_actor_id" not in rpc.call_args.kwargs["json"]


def test_override_forwards_assessment_and_expected_score(api):
    _, c, _, rpc = api
    rpc.return_value = {"assessment_id": ASSESSMENT, "competency_name": "Python", "score": 70, "event_id": 3}
    r = c.post(ROOT + "/score-override", json={"assessment_id": ASSESSMENT, "competency_name": "Python", "expected_score": None, "expected_event_id": None, "new_score": 70, "reason": "Human review"})
    assert r.status_code == 200
    assert rpc.call_args.kwargs["json"]["p_expected_score"] is None
    assert rpc.call_args.kwargs["json"]["p_assessment_id"] == ASSESSMENT
    assert "p_actor_id" not in rpc.call_args.kwargs["json"]


@pytest.mark.parametrize("new_score, reason", [(True, "Reason"), (101, "Reason"), (-1, "Reason"), (40, "   ")])
def test_invalid_overrides_never_reach_rpc(api, new_score, reason):
    _, c, _, rpc = api
    r = c.post(ROOT + "/score-override", json={"assessment_id": ASSESSMENT, "competency_name": "Python", "expected_score": 80, "expected_event_id": None, "new_score": new_score, "reason": reason})
    assert r.status_code == 422
    rpc.assert_not_called()


def test_mismatched_review_identity_and_malformed_event_are_rejected(api):
    _, c, _, rpc = api
    rpc.return_value = {**REVIEW, "application_id": str(uuid4())}
    assert c.get(ROOT + "/review").status_code == 502
    bad = deepcopy(REVIEW); bad["events"][0]["updated_value"] = 101
    rpc.return_value = bad
    assert c.get(ROOT + "/review").status_code == 502


def test_calculated_score_from_rpc_is_not_trusted(api):
    _, c, _, rpc = api
    rpc.return_value = {**REVIEW, "adjusted_overall_score": 100}
    assert c.get(ROOT + "/review").status_code == 502


def test_no_assessment_has_no_adjusted_score(api):
    module, c, _, rpc = api
    rpc.return_value = {**REVIEW, "assessment_id": None, "overrides": [], "events": []}
    response = c.get(ROOT + "/review")
    assert response.status_code == 200
    assert response.json()["adjusted_overall_score"] is None
    assert response.json()["adjusted_coverage"] is None
    module.get_latest_application_assessment.assert_not_called()


def test_adjusted_score_preserves_incomplete_coverage_and_original_ai(api):
    module, c, _, rpc = api
    assessment = module.get_latest_application_assessment.return_value["assessment"]
    assessment.assessment_result.competencies.append(SimpleNamespace(competency_name="SQL", score=None))
    context = module.get_application_assessment_context.return_value
    context.competency_framework.competencies[0].weight = 60
    context.competency_framework.competencies.append(SimpleNamespace(name="SQL", weight=40))
    response = c.get(ROOT + "/review")
    assert response.status_code == 200
    assert response.json()["adjusted_overall_score"] is None
    assert response.json()["adjusted_coverage"] == 60
    assert assessment.assessment_result.competencies[0].score == 80


def test_adjusted_score_uses_captured_weights_without_mutating_ai_result(api):
    module, c, _, _ = api
    assessment = module.get_latest_application_assessment.return_value["assessment"]
    assessment.assessment_result.competencies.append(SimpleNamespace(competency_name="SQL", score=50))
    framework = module.get_application_assessment_context.return_value.competency_framework
    framework.competencies[0].weight = 60
    framework.competencies.append(SimpleNamespace(name="SQL", weight=40))
    response = c.get(ROOT + "/review")
    assert response.status_code == 200
    assert response.json()["adjusted_overall_score"] == 62
    assert response.json()["adjusted_coverage"] == 100
    assert [x.score for x in assessment.assessment_result.competencies] == [80, 50]


def test_manual_score_for_unscored_competency_updates_coverage_without_fabricating_ai(api):
    module, c, _, rpc = api
    assessment = module.get_latest_application_assessment.return_value["assessment"]
    assessment.assessment_result.competencies.append(SimpleNamespace(competency_name="SQL", score=None))
    framework = module.get_application_assessment_context.return_value.competency_framework
    framework.competencies[0].weight = 60
    framework.competencies.append(SimpleNamespace(name="SQL", weight=40))
    updated = deepcopy(REVIEW)
    updated["overrides"].append({"competency_name": "SQL", "score": 50, "event_id": 2})
    rpc.return_value = updated
    response = c.get(ROOT + "/review")
    assert response.status_code == 200
    assert response.json()["adjusted_overall_score"] == 62
    assert response.json()["adjusted_coverage"] == 100
    assert assessment.assessment_result.competencies[1].score is None


def test_rejects_new_assessment_or_unknown_override(api):
    module, c, _, rpc = api
    module.get_latest_application_assessment.return_value["assessment"].assessment_id = uuid4()
    assert c.get(ROOT + "/review").status_code == 409
    module.get_latest_application_assessment.return_value["assessment"].assessment_id = UUID(ASSESSMENT)
    changed = deepcopy(REVIEW); changed["overrides"][0]["competency_name"] = "Unknown"
    rpc.return_value = changed
    assert c.get(ROOT + "/review").status_code == 502


def test_ownership_failure_prevents_review_rpc(api):
    module, c, owned, rpc = api
    owned.side_effect = module.HTTPException(404, "Application unavailable.")
    assert c.get(ROOT + "/review").status_code == 404
    rpc.assert_not_called()


@pytest.mark.parametrize("status", [401, 404, 409, 422])
def test_review_rpc_error_mapping_does_not_reflect_upstream_details(cloud_app, monkeypatch, status):
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(return_value=httpx.Response(status, json={"code": f"PT{status}", "message": "sensitive"})))
    with pytest.raises(cloud_app.HTTPException) as exc:
        cloud_app.cloud("POST", "/rest/v1/rpc/change_candidate_stage", TOKEN, json={})
    assert exc.value.status_code == status
    assert "sensitive" not in exc.value.detail
