import time
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest


EXPECTED = {
    "must_have": ["Python", "FastAPI"],
    "nice_to_have": ["AWS"],
    "years_of_experience": ["3-5 years"],
    "industries": [],
    "certifications": [],
    "languages": [],
}


@pytest.fixture
def extraction_api(
    client, auth_headers, local_app, monkeypatch
):
    monkeypatch.setenv("JD_AI_ENABLED", "true")

    fake = MagicMock(
        return_value=local_app.JDRequirements(**EXPECTED)
    )

    monkeypatch.setattr(
        local_app, "extract_requirements", fake
    )

    response = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "AI Extraction Test"},
    )

    assert response.status_code == 201

    path = (
        f"/clients/{response.json()['id']}/jd-requirements"
    )

    return path, fake


def test_successful_extraction(
    client, auth_headers, extraction_api
):
    path, fake = extraction_api

    response = client.post(
        path,
        headers=auth_headers,
        json={"job_description": "Python and FastAPI required"},
    )

    assert response.status_code == 200
    assert response.json() == EXPECTED

    fake.assert_called_once_with(
        "Python and FastAPI required"
    )

    jobs_path = path.replace("/jd-requirements", "/jobs")

    assert client.get(
        jobs_path, headers=auth_headers
    ).json() == []


@pytest.mark.parametrize("payload", [
    {"job_description": ""},
    {"job_description": " "},
    {"job_description": "x" * 10001},
    {},
    {"job_description": 123},
])
def test_invalid_extraction_request(
    client, auth_headers, extraction_api, payload
):
    path, fake = extraction_api

    response = client.post(
        path,
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422
    fake.assert_not_called()


def test_extraction_without_auth(client, extraction_api):
    path, fake = extraction_api

    response = client.post(
        path,
        json={"job_description": "Python Engineer"},
    )

    assert response.status_code == 401
    fake.assert_not_called()


def test_extraction_wrong_owner(
    client, local_app, extraction_api
):
    path, fake = extraction_api

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "local-demo",
            "exp": int(time.time()) + 600,
        },
        local_app.SECRET,
        algorithm="HS256",
    )

    response = client.post(
        path,
        headers={"Authorization": f"Bearer {token}"},
        json={"job_description": "Python Engineer"},
    )

    assert response.status_code == 404
    fake.assert_not_called()


def test_extraction_unknown_client(
    client, auth_headers, extraction_api
):
    _, fake = extraction_api

    response = client.post(
        f"/clients/{uuid4()}/jd-requirements",
        headers=auth_headers,
        json={"job_description": "Python Engineer"},
    )

    assert response.status_code == 404
    fake.assert_not_called()


def test_extraction_disabled(
    client, auth_headers, extraction_api, monkeypatch
):
    path, fake = extraction_api
    monkeypatch.delenv("JD_AI_ENABLED", raising=False)

    response = client.post(
        path,
        headers=auth_headers,
        json={"job_description": "Python Engineer"},
    )

    assert response.status_code == 503
    fake.assert_not_called()


def test_extraction_failure(
    client, auth_headers, local_app, extraction_api
):
    path, fake = extraction_api

    fake.side_effect = local_app.JDExtractionError(
        "Simulated AI failure"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json={"job_description": "Python Engineer"},
    )

    assert response.status_code == 503