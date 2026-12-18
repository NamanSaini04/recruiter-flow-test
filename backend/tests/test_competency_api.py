import sys

from contextlib import closing
from unittest.mock import Mock
from uuid import uuid4

import pytest


def valid_payload():
    return {
        "title": "AI Engineer",
        "job_description": (
            "Python, SQL and machine learning required."
        ),
        "hiring_manager_notes": (
            "Model deployment experience preferred."
        ),
    }


def generated_framework():
    return {
        "competencies": [
            {
                "name": f"Competency {i + 1}",
                "description": "Job-relevant competency",
                "weight": 20,
            }
            for i in range(5)
        ]
    }


@pytest.fixture
def competency_api(
    client, auth_headers, monkeypatch
):
    module = sys.modules["main"]

    monkeypatch.setenv(
        "COMPETENCY_AI_ENABLED", "true"
    )

    monkeypatch.delenv(
        "OPENAI_API_KEY", raising=False
    )

    generator = Mock(
        return_value=generated_framework()
    )

    monkeypatch.setattr(
        module,
        "generate_competencies",
        generator,
    )

    response = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Competency Test Company"},
    )

    assert response.status_code == 201

    client_id = response.json()["id"]

    path = f"/clients/{client_id}/competencies"

    return module, path, generator, client_id


def test_successful_generation(
    client, auth_headers, competency_api
):
    module, path, generator, client_id = competency_api

    response = client.post(
        path,
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 200

    result = response.json()["competencies"]

    assert len(result) == 5

    assert sum(
        item["weight"] for item in result
    ) == 100

    generator.assert_called_once()

    data = generator.call_args.args[0]
    assert data.title == "AI Engineer"

    # Generating competencies must not create a job.
    jobs = client.get(
        f"/clients/{client_id}/jobs",
        headers=auth_headers,
    )

    assert jobs.status_code == 200
    assert jobs.json() == []


def test_requires_authentication(
    client, competency_api
):
    module, path, generator, client_id = competency_api

    response = client.post(
        path,
        json=valid_payload(),
    )

    assert response.status_code == 401
    generator.assert_not_called()


def test_unknown_client(
    client, auth_headers, competency_api
):
    module, path, generator, client_id = competency_api

    response = client.post(
        f"/clients/{uuid4()}/competencies",
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 404
    generator.assert_not_called()


def test_other_owner(
    client, auth_headers, competency_api
):
    module, path, generator, client_id = competency_api

    other_client = str(uuid4())
    other_owner = str(uuid4())

    with closing(module.connect()) as db:
        with db:
            db.execute(
                """
                INSERT INTO talent_clients
                    (id, owner_id, name)
                VALUES (?, ?, ?)
                """,
                (
                    other_client,
                    other_owner,
                    "Other Owner Company",
                ),
            )

    response = client.post(
        f"/clients/{other_client}/competencies",
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 404
    generator.assert_not_called()


def test_invalid_client_uuid(
    client, auth_headers, competency_api
):
    module, path, generator, client_id = competency_api

    response = client.post(
        "/clients/invalid-uuid/competencies",
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 422
    generator.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"title": ""},
    {"job_description": "   "},
    {"job_description": "A" * 10001},
    {"hiring_manager_notes": "A" * 5001},
    {"unexpected_field": "invalid"},
    {"jd_requirements": {}},
])
def test_invalid_input(
    client, auth_headers, competency_api, changes
):
    module, path, generator, client_id = competency_api

    payload = valid_payload()
    payload.update(changes)

    response = client.post(
        path,
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422
    generator.assert_not_called()


def test_feature_disabled(
    client, auth_headers, competency_api, monkeypatch
):
    module, path, generator, client_id = competency_api

    monkeypatch.setenv(
        "COMPETENCY_AI_ENABLED", "false"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 503
    generator.assert_not_called()


def test_provider_failure(
    client, auth_headers, competency_api
):
    module, path, generator, client_id = competency_api

    generator.side_effect = module.CompetencyGenerationError(
        "Private provider error details"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json=valid_payload(),
    )

    assert response.status_code == 503

    assert response.json()["detail"] == (
        "Unable to generate competencies. Please try again."
    )

    assert "Private provider" not in response.text