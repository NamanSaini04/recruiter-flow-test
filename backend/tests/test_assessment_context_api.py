from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from fastapi import HTTPException
from fastapi.testclient import TestClient


OWNER, CLIENT, JOB, APP = [
    str(uuid4()) for _ in range(4)
]

TOKEN = "synthetic-recruiter-token"

PATH = (
    f"/clients/{CLIENT}/jobs/{JOB}/"
    f"applications/{APP}/assessment-context"
)


CONTEXT = {
    "application_id": APP,
    "job_id": JOB,
    "competency_revision": 1,
    "screening_revision": 2,
    "competency_framework": {
        "competencies": [
            {
                "name": "SQL",
                "description": "Data querying and analysis",
                "weight": 100,
            }
        ]
    },
    "screening_questionnaire": {
        "questions": [
            {
                "competency_name": "SQL",
                "question": "Describe your SQL experience.",
                "evaluation_guidance": "Evaluate practical evidence.",
            }
        ]
    },
    "captured_at": "2026-12-22T12:00:00Z",
}


@pytest.fixture
def assessment(cloud_app, monkeypatch):

    mode = {
        "authenticated": True,
        "owned": True,
        "status": 200,
        "body": [deepcopy(CONTEXT)],
        "timeout": False,
    }

    calls = []
    ownership_calls = []

    def fake_identity():

        if not mode["authenticated"]:
            raise HTTPException(
                401,
                "Authentication required.",
            )

        return OWNER, TOKEN

    def fake_job(client_id, job_id, user):

        ownership_calls.append(
            (str(client_id), str(job_id), user)
        )

        assert str(client_id) == CLIENT
        assert str(job_id) == JOB
        assert user == (OWNER, TOKEN)

        if not mode["owned"]:
            raise HTTPException(
                404,
                "Requisition unavailable.",
            )

        # Current role revision deliberately differs
        # from the historical application revision.

        return {"screening_revision": 9}, TOKEN

    def fake_request(method, url, **kwargs):

        calls.append((method, url, kwargs))

        assert method == "POST"
        assert url.endswith(
            "/rest/v1/rpc/get_application_assessment_context"
        )

        if mode["timeout"]:
            raise httpx.ReadTimeout("Synthetic timeout")

        return httpx.Response(
            mode["status"],
            json=mode["body"],
        )

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        fake_identity,
    )

    monkeypatch.setattr(
        cloud_app,
        "require_owned_application_job",
        fake_job,
    )

    monkeypatch.setattr(
        httpx,
        "request",
        fake_request,
    )

    with TestClient(cloud_app.app) as client:
        yield SimpleNamespace(
            client=client,
            mode=mode,
            calls=calls,
            ownership_calls=ownership_calls,
            app=cloud_app,
        )


def test_owner_receives_historical_context(assessment):

    result = assessment.client.get(PATH)

    assert result.status_code == 200, result.text
    assert result.json() == CONTEXT

    assert result.headers["cache-control"] == "no-store"

    assert len(assessment.ownership_calls) == 1
    assert len(assessment.calls) == 1

    _, _, request = assessment.calls[0]

    assert request["headers"]["Authorization"] == (
        f"Bearer {TOKEN}"
    )

    assert request["headers"]["apikey"] == assessment.app.KEY

    assert request["json"] == {
        "p_client_id": CLIENT,
        "p_job_id": JOB,
        "p_application_id": APP,
    }


def test_anonymous_access_denied(assessment):

    assessment.mode["authenticated"] = False

    result = assessment.client.get(PATH)

    assert result.status_code == 401
    assert assessment.ownership_calls == []
    assert assessment.calls == []


def test_other_recruiter_denied(assessment):

    assessment.mode["owned"] = False

    result = assessment.client.get(PATH)

    assert result.status_code == 404

    assert result.json() == {
        "detail": "Requisition unavailable.",
    }

    assert len(assessment.ownership_calls) == 1
    assert assessment.calls == []


def test_invalid_application_uuid(assessment):

    result = assessment.client.get(
        PATH.replace(APP, "invalid-uuid")
    )

    assert result.status_code == 422
    assert assessment.ownership_calls == []
    assert assessment.calls == []


@pytest.mark.parametrize(
    "status,detail",
    [
        (401, "Authentication required."),
        (404, "Application unavailable."),
        (409, "Assessment context unavailable."),
        (422, "Invalid application identifiers."),
    ],
)
def test_rpc_error_mapping(
    assessment, status, detail
):

    assessment.mode["status"] = status

    assessment.mode["body"] = {
        "code": f"PT{status}",
        "message": "SYNTHETIC_PRIVATE_ERROR",
    }

    result = assessment.client.get(PATH)

    assert result.status_code == status

    assert result.json() == {
        "detail": detail,
    }

    assert "SYNTHETIC_PRIVATE_ERROR" not in result.text

    assert len(assessment.calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        [CONTEXT, CONTEXT],
    ],
)
def test_invalid_rpc_response_shape(
    assessment, body
):

    assessment.mode["body"] = body

    result = assessment.client.get(PATH)

    assert result.status_code == 502


@pytest.mark.parametrize(
    "field,value",
    [
        ("application_id", str(uuid4())),
        ("job_id", str(uuid4())),
        ("screening_revision", True),
        (
            "competency_framework",
            {
                "competencies": [
                    {
                        "name": "SQL",
                        "description": "SQL analysis",
                        "weight": 90,
                    }
                ]
            },
        ),
        (
            "screening_questionnaire",
            {
                "questions": [
                    {
                        "competency_name": "Python",
                        "question": "Describe Python experience.",
                        "evaluation_guidance": "Review evidence.",
                    }
                ]
            },
        ),
        ("captured_at", "2026-12-22T12:00:00"),
        ("unexpected_field", "private value"),
    ],
)
def test_invalid_context_data(
    assessment, field, value
):

    record = deepcopy(CONTEXT)
    record[field] = value

    assessment.mode["body"] = [record]

    result = assessment.client.get(PATH)

    assert result.status_code == 502


def test_database_timeout(assessment):

    assessment.mode["timeout"] = True

    result = assessment.client.get(PATH)

    assert result.status_code == 503