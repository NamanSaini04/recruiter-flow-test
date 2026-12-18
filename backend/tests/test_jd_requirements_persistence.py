import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def requirements():
    return {
        "must_have": ["Python", "SQL"],
        "nice_to_have": ["AWS"],
        "years_of_experience": ["3 years"],
        "industries": ["Technology"],
        "certifications": [],
        "languages": ["English"],
    }


@pytest.fixture
def job_path(client, auth_headers):
    response = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Requirements Test Company"},
    )

    assert response.status_code == 201

    return f"/clients/{response.json()['id']}/jobs"


def create_job(client, auth_headers, job_path, **extra):
    response = client.post(
        job_path,
        headers=auth_headers,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            **extra,
        },
    )

    assert response.status_code == 201
    return response.json()


def test_save_requirements(
    client, local_app, auth_headers, job_path, requirements
):
    job = create_job(
        client,
        auth_headers,
        job_path,
        jd_requirements=requirements,
    )

    assert job["jd_requirements"] == requirements

    with closing(local_app.connect()) as db:
        stored = db.execute(
            "SELECT jd_requirements FROM talent_roles WHERE id=?",
            (job["id"],),
        ).fetchone()[0]

    assert isinstance(stored, str)
    assert json.loads(stored) == requirements

    response = client.get(job_path, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()[0]["jd_requirements"] == requirements


def test_edit_requirements(
    client, auth_headers, job_path, requirements
):
    job = create_job(
        client,
        auth_headers,
        job_path,
        jd_requirements=requirements,
    )

    updated = {
        **requirements,
        "must_have": ["Python", "PyTorch"],
    }

    response = client.patch(
        f"{job_path}/{job['id']}",
        headers=auth_headers,
        json={"jd_requirements": updated},
    )

    assert response.status_code == 200
    assert response.json()["jd_requirements"] == updated
    assert response.json()["title"] == "AI Engineer"

    saved = client.get(job_path, headers=auth_headers).json()[0]

    assert saved["jd_requirements"] == updated


def test_clear_requirements(
    client, auth_headers, job_path, requirements
):
    job = create_job(
        client,
        auth_headers,
        job_path,
        jd_requirements=requirements,
    )

    response = client.patch(
        f"{job_path}/{job['id']}",
        headers=auth_headers,
        json={"jd_requirements": None},
    )

    assert response.status_code == 200
    assert response.json()["jd_requirements"] is None

    saved = client.get(job_path, headers=auth_headers).json()[0]

    assert saved["jd_requirements"] is None


def test_requirements_are_optional(
    client, auth_headers, job_path
):
    job = create_job(client, auth_headers, job_path)

    assert job["jd_requirements"] is None

    saved = client.get(job_path, headers=auth_headers).json()[0]

    assert saved["jd_requirements"] is None


def test_unrelated_edit_preserves_requirements(
    client, auth_headers, job_path, requirements
):
    job = create_job(
        client,
        auth_headers,
        job_path,
        jd_requirements=requirements,
    )

    response = client.patch(
        f"{job_path}/{job['id']}",
        headers=auth_headers,
        json={"title": "Senior AI Engineer"},
    )

    assert response.status_code == 200
    assert response.json()["jd_requirements"] == requirements


@pytest.mark.parametrize("changes", [
    {"must_have": "Python"},
    {"nice_to_have": [123]},
    {"languages": [" "]},
    {"certifications": ["x" * 301]},
    {"industries": ["Technology"] * 31},
    {"unknown_field": []},
])
def test_invalid_requirements_rejected(
    client, auth_headers, job_path, requirements, changes
):
    invalid = {**requirements, **changes}

    response = client.post(
        job_path,
        headers=auth_headers,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            "jd_requirements": invalid,
        },
    )

    assert response.status_code == 422
    assert client.get(
        job_path, headers=auth_headers
    ).json() == []

    job = create_job(
        client,
        auth_headers,
        job_path,
        jd_requirements=requirements,
    )

    response = client.patch(
        f"{job_path}/{job['id']}",
        headers=auth_headers,
        json={"jd_requirements": invalid},
    )

    assert response.status_code == 422

    saved = client.get(job_path, headers=auth_headers).json()[0]

    assert saved["jd_requirements"] == requirements

def test_cloud_requirements_persistence(
    cloud_app, monkeypatch, requirements
):
    owner = "10000000-0000-4000-8000-000000000001"
    client_id = "20000000-0000-4000-8000-000000000001"

    edited = {
        **requirements,
        "must_have": ["Python", "PyTorch"],
    }

    stored = {}

    def fake_cloud(method, path, token=None, **kwargs):
        assert token == "test-token"

        if path == "/auth/v1/user":
            return {"id": owner}

        if path == "/rest/v1/talent_clients":
            assert kwargs["params"]["owner_id"] == f"eq.{owner}"
            assert kwargs["params"]["id"] == f"eq.{client_id}"

            return [{"id": client_id}]

        if path == "/rest/v1/talent_roles":

            if method == "POST":
                record = kwargs["json"]

                assert record["owner_id"] == owner
                assert record["client_id"] == client_id
                assert isinstance(record["jd_requirements"], dict)
                assert record["jd_requirements"] == requirements

                stored.update(record)
                return [dict(stored)]

            if method == "GET":
                return [dict(stored)]

            if method == "PATCH":
                params = kwargs["params"]

                assert params["owner_id"] == f"eq.{owner}"
                assert params["client_id"] == f"eq.{client_id}"
                assert params["id"] == f"eq.{stored['id']}"
                assert params["status"] == "eq.Draft"

                changes = kwargs["json"]

                assert isinstance(changes["jd_requirements"], dict)
                assert changes["jd_requirements"] == edited

                stored.update(changes)
                return [dict(stored)]

        raise AssertionError(
            f"Unexpected cloud request: {method} {path}"
        )

    monkeypatch.setattr(cloud_app, "cloud", fake_cloud)

    headers = {"Authorization": "Bearer test-token"}
    path = f"/clients/{client_id}/jobs"

    with TestClient(cloud_app.app) as client:
        created = client.post(
            path,
            headers=headers,
            json={
                "title": "AI Engineer",
                "location": "Dubai",
                "jd_requirements": requirements,
            },
        )

        assert created.status_code == 201
        assert created.json()["jd_requirements"] == requirements

        job_id = created.json()["id"]

        updated = client.patch(
            f"{path}/{job_id}",
            headers=headers,
            json={"jd_requirements": edited},
        )

        assert updated.status_code == 200
        assert updated.json()["jd_requirements"] == edited

        retrieved = client.get(path, headers=headers)

        assert retrieved.status_code == 200
        assert retrieved.json()[0]["jd_requirements"] == edited