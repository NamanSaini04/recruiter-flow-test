from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


OWNER, CLIENT, JOB, APP, ASSESSMENT = [
    str(uuid4()) for _ in range(5)
]

TOKEN = "synthetic-recruiter-token"

URL = (
    f"/clients/{CLIENT}/jobs/{JOB}"
    f"/applications/{APP}/assessment"
)

FRAMEWORK = {
    "competencies": [
        {
            "name": "Python",
            "description": "Python data analysis",
            "weight": 60,
        },
        {
            "name": "SQL",
            "description": "Database analysis",
            "weight": 40,
        },
    ]
}

QUESTIONNAIRE = {
    "questions": [
        {
            "competency_name": "Python",
            "question": "Describe your Python experience.",
            "evaluation_guidance": "Look for relevant examples.",
        },
        {
            "competency_name": "SQL",
            "question": "Describe your SQL experience.",
            "evaluation_guidance": "Look for querying experience.",
        },
    ]
}

CONTEXT = {
    "application_id": APP,
    "job_id": JOB,
    "competency_revision": 1,
    "screening_revision": 4,
    "competency_framework": FRAMEWORK,
    "screening_questionnaire": QUESTIONNAIRE,
    "captured_at": "2026-12-22T10:00:00Z",
}

RECORD = {
    "assessment_id": ASSESSMENT,
    "application_id": APP,
    "job_id": JOB,
    "competency_revision": 1,
    "screening_revision": 4,
    "model_id": "test-model",
    "rubric_version": "v1",
    "assessment_result": {
        "competencies": [
            {
                "competency_name": "Python",
                "score": 80,
                "rationale": "Relevant Python evidence.",
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 1,
                        "quote": "Used Python to analyse data.",
                    }
                ],
                "missing_evidence": [],
            },
            {
                "competency_name": "SQL",
                "score": 70,
                "rationale": "Relevant SQL evidence.",
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 2,
                        "quote": "Used SQL joins.",
                    }
                ],
                "missing_evidence": [],
            },
        ]
    },
    "overall_score": 76,
    "coverage": 100,
    "cv_text_available": True,
    "generated_by": OWNER,
    "generated_at": "2026-12-22T11:00:00Z",
}


@pytest.fixture
def assessment_api(cloud_app, monkeypatch):

    state = {
        "rows": [deepcopy(RECORD)],
    }

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (OWNER, TOKEN),
    )

    def fake_owned_job(client_id, job_id, user):
        assert str(client_id) == CLIENT
        assert str(job_id) == JOB
        assert user == (OWNER, TOKEN)

        return {
            "id": JOB,
            "screening_revision": 4,
        }, TOKEN

    def fake_cloud(method, path, token=None, **kwargs):

        assert method == "POST"
        assert token == TOKEN

        assert kwargs["json"] == {
            "p_client_id": CLIENT,
            "p_job_id": JOB,
            "p_application_id": APP,
        }

        if path == (
            "/rest/v1/rpc/"
            "get_latest_application_assessment"
        ):
            return state["rows"]

        if path == (
            "/rest/v1/rpc/"
            "get_application_assessment_context"
        ):
            return [deepcopy(CONTEXT)]

        raise AssertionError(f"Unexpected RPC: {path}")

    monkeypatch.setattr(
        cloud_app,
        "require_owned_application_job",
        fake_owned_job,
    )

    monkeypatch.setattr(
        cloud_app,
        "cloud",
        fake_cloud,
    )

    with TestClient(cloud_app.app) as client:
        yield client, state


def test_get_saved_assessment(assessment_api):

    client, state = assessment_api

    response = client.get(URL)

    assert response.status_code == 200, response.text

    result = response.json()["assessment"]

    assert result["assessment_id"] == ASSESSMENT
    assert result["application_id"] == APP
    assert result["overall_score"] == 76
    assert result["coverage"] == 100

    assert response.headers["cache-control"] == "no-store"


def test_application_without_assessment(assessment_api):

    client, state = assessment_api

    state["rows"] = []

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"assessment": None}
    assert response.headers["cache-control"] == "no-store"


def test_incomplete_assessment(assessment_api):

    client, state = assessment_api

    record = state["rows"][0]

    sql = record["assessment_result"]["competencies"][1]

    sql["score"] = None
    sql["evidence"] = []
    sql["missing_evidence"] = ["Specific SQL example."]

    record["overall_score"] = None
    record["coverage"] = 60

    response = client.get(URL)

    assert response.status_code == 200

    result = response.json()["assessment"]

    assert result["overall_score"] is None
    assert result["coverage"] == 60


@pytest.mark.parametrize(
    "field,value",
    [
        ("application_id", str(uuid4())),
        ("job_id", str(uuid4())),
        ("generated_by", str(uuid4())),
        ("screening_revision", 999),
        ("competency_revision", 999),
        ("overall_score", 99),
        ("coverage", 50),
        ("coverage", True),
    ],
)
def test_invalid_assessment_metadata(
    assessment_api, field, value
):

    client, state = assessment_api

    state["rows"][0][field] = value

    response = client.get(URL)

    assert response.status_code == 502


def test_invalid_rpc_response(assessment_api):

    client, state = assessment_api

    state["rows"] = {"unexpected": "response"}

    response = client.get(URL)

    assert response.status_code == 502


def test_anonymous_access_denied(cloud_app):

    with TestClient(cloud_app.app) as client:
        response = client.get(URL)

    assert response.status_code == 401

@pytest.mark.parametrize(
    "status,expected_detail",
    [
        (401, "Authentication required."),
        (404, "Application unavailable."),
        (409, "Assessment context unavailable."),
        (422, "Invalid application identifiers."),
    ],
)
def test_assessment_rpc_error_mapping(
    cloud_app,
    monkeypatch,
    status,
    expected_detail,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        return httpx.Response(
            status,
            json={
                "code": f"PT{status}",
                "message": "Internal database information.",
            },
        )

    monkeypatch.setattr(httpx, "request", fake_request)

    with pytest.raises(HTTPException) as exc:

        cloud_app.cloud(
            "POST",
            "/rest/v1/rpc/get_latest_application_assessment",
            TOKEN,
            json={
                "p_client_id": CLIENT,
                "p_job_id": JOB,
                "p_application_id": APP,
            },
        )

    assert exc.value.status_code == status
    assert exc.value.detail == expected_detail


@pytest.mark.parametrize(
    "body",
    [
        b"Invalid JSON",
        b"[]",
        b'{"code":"PT404"}',
        b'{"message":"Internal database information."}',
    ],
)
def test_malformed_assessment_rpc_error(
    cloud_app,
    monkeypatch,
    body,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        return httpx.Response(
            409,
            content=body,
        )

    monkeypatch.setattr(httpx, "request", fake_request)

    with pytest.raises(HTTPException) as exc:

        cloud_app.cloud(
            "POST",
            "/rest/v1/rpc/get_latest_application_assessment",
            TOKEN,
            json={
                "p_client_id": CLIENT,
                "p_job_id": JOB,
                "p_application_id": APP,
            },
        )

    assert exc.value.status_code == 502
    assert (
        exc.value.detail
        == "Invalid assessment service response."
    )