import json
import sys

from contextlib import closing
from uuid import uuid4

import pytest
from unittest.mock import Mock

def framework():
    return {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming proficiency",
                "weight": 60,
            },
            {
                "name": "SQL",
                "description": "Data querying skills",
                "weight": 40,
            },
        ]
    }


@pytest.fixture
def competency_job(client, auth_headers):

    parent = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Competency Persistence Company"},
    )

    assert parent.status_code == 201

    client_id = parent.json()["id"]
    jobs_path = f"/clients/{client_id}/jobs"

    response = client.post(
        jobs_path,
        headers=auth_headers,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            "competency_framework": framework(),
        },
    )

    assert response.status_code == 201

    record = response.json()

    assert record["competency_framework"] == framework()

    return jobs_path, f"{jobs_path}/{record['id']}", record["id"]


def test_framework_round_trip(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    response = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()[0]["competency_framework"] == framework()

    module = sys.modules["main"]

    with closing(module.connect()) as db:
        row = db.execute(
            """
            SELECT competency_framework
            FROM talent_roles
            WHERE id = ?
            """,
            (job_id,),
        ).fetchone()

    assert isinstance(row["competency_framework"], str)
    assert json.loads(row["competency_framework"]) == framework()


def test_framework_optional(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    response = client.post(
        jobs_path,
        headers=auth_headers,
        json={
            "title": "Data Analyst",
            "location": "Dubai",
        },
    )

    assert response.status_code == 201
    assert response.json()["competency_framework"] is None


def test_edit_framework(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    updated = framework()
    updated["competencies"][0]["weight"] = 55
    updated["competencies"][1]["weight"] = 45

    response = client.patch(
        path,
        headers=auth_headers,
        json={"competency_framework": updated},
    )

    assert response.status_code == 200
    assert response.json()["competency_framework"] == updated

    saved = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert saved.json()[0]["competency_framework"] == updated


def test_unrelated_update_preserves_framework(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    response = client.patch(
        path,
        headers=auth_headers,
        json={"location": "Abu Dhabi"},
    )

    assert response.status_code == 200
    assert response.json()["competency_framework"] == framework()

    saved = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert saved.json()[0]["competency_framework"] == framework()


def test_clear_framework(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    response = client.patch(
        path,
        headers=auth_headers,
        json={"competency_framework": None},
    )

    assert response.status_code == 200
    assert response.json()["competency_framework"] is None

    saved = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert saved.json()[0]["competency_framework"] is None


INVALID_FRAMEWORKS = [
    {"competencies": []},
    {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming",
                "weight": 90,
            }
        ]
    },
    {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming",
                "weight": 50,
            },
            {
                "name": "python",
                "description": "Duplicate",
                "weight": 50,
            },
        ]
    },
    {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming",
                "weight": "100",
            }
        ]
    },
    {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming",
                "weight": 100,
                "unexpected": True,
            }
        ]
    },
]


@pytest.mark.parametrize(
    "invalid_framework", INVALID_FRAMEWORKS
)
def test_invalid_create(
    client, auth_headers, competency_job,
    invalid_framework
):
    jobs_path, path, job_id = competency_job

    response = client.post(
        jobs_path,
        headers=auth_headers,
        json={
            "title": "Invalid Requisition",
            "location": "Dubai",
            "competency_framework": invalid_framework,
        },
    )

    assert response.status_code == 422

    saved = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert len(saved.json()) == 1


@pytest.mark.parametrize(
    "invalid_framework", INVALID_FRAMEWORKS
)
def test_invalid_update_preserves_framework(
    client, auth_headers, competency_job,
    invalid_framework
):
    jobs_path, path, job_id = competency_job

    response = client.patch(
        path,
        headers=auth_headers,
        json={
            "competency_framework": invalid_framework,
        },
    )

    assert response.status_code == 422

    saved = client.get(
        jobs_path,
        headers=auth_headers,
    )

    assert saved.json()[0]["competency_framework"] == framework()


def test_wrong_client(
    client, auth_headers, competency_job
):
    jobs_path, path, job_id = competency_job

    another = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Another Company"},
    )

    assert another.status_code == 201

    other_id = another.json()["id"]

    response = client.patch(
        f"/clients/{other_id}/jobs/{job_id}",
        headers=auth_headers,
        json={"competency_framework": None},
    )

    assert response.status_code == 404


def test_missing_authentication(
    client, competency_job
):
    jobs_path, path, job_id = competency_job

    response = client.patch(
        path,
        json={"competency_framework": None},
    )

    assert response.status_code == 401


def test_other_owner_cannot_edit_framework(
    client, auth_headers, competency_job
):
    module = sys.modules["main"]

    other_owner = str(uuid4())
    other_client = str(uuid4())
    other_job = str(uuid4())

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

            db.execute(
                """
                INSERT INTO talent_roles (
                    id, client_id, owner_id,
                    title, location, status,
                    competency_framework
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    other_job,
                    other_client,
                    other_owner,
                    "AI Engineer",
                    "Dubai",
                    "Draft",
                    json.dumps(framework()),
                ),
            )

    response = client.patch(
        f"/clients/{other_client}/jobs/{other_job}",
        headers=auth_headers,
        json={"competency_framework": None},
    )

    assert response.status_code == 404

    with closing(module.connect()) as db:
        row = db.execute(
            """
            SELECT competency_framework
            FROM talent_roles
            WHERE id = ?
            """,
            (other_job,),
        ).fetchone()

    assert json.loads(row["competency_framework"]) == framework()

@pytest.fixture
def cloud_competency_service(client, monkeypatch):

    module = sys.modules["main"]

    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())
    token = "test-cloud-token"

    record = {
        "id": job_id,
        "client_id": client_id,
        "owner_id": owner,
        "title": "AI Engineer",
        "location": "Dubai",
        "status": "Draft",
        "competency_framework": framework(),
    }

    monkeypatch.setattr(module, "LOCAL", False)

    monkeypatch.setitem(
        module.app.dependency_overrides,
        module.identity,
        lambda: (owner, token),
    )

    def fake_cloud(method, path, supplied_token, **kwargs):

        assert supplied_token == token

        if path == "/rest/v1/talent_clients":
            assert method == "GET"

            params = kwargs["params"]

            assert params["owner_id"] == "eq." + owner
            assert params["id"] == "eq." + client_id

            return [{"id": client_id}]

        if path == "/rest/v1/talent_roles":

            if method == "POST":
                return [dict(kwargs["json"])]

            if method == "GET":
                params = kwargs["params"]

                assert params["owner_id"] == "eq." + owner
                assert params["client_id"] == "eq." + client_id

                return [dict(record)]

            if method == "PATCH":
                params = kwargs["params"]

                assert params["owner_id"] == "eq." + owner
                assert params["client_id"] == "eq." + client_id
                assert params["id"] == "eq." + job_id
                assert params["status"] == "eq.Draft"

                record.update(kwargs["json"])

                return [dict(record)]

        raise AssertionError(
            f"Unexpected cloud request: {method} {path}"
        )

    mocked_cloud = Mock(side_effect=fake_cloud)

    monkeypatch.setattr(
        module,
        "cloud",
        mocked_cloud,
    )

    jobs_path = f"/clients/{client_id}/jobs"
    job_path = f"{jobs_path}/{job_id}"

    return jobs_path, job_path, mocked_cloud, record

def test_cloud_competency_create(
    client, cloud_competency_service
):
    jobs_path, job_path, cloud, record = (
        cloud_competency_service
    )

    response = client.post(
        jobs_path,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            "competency_framework": framework(),
        },
    )

    assert response.status_code == 201

    sent = cloud.call_args.kwargs["json"]

    assert isinstance(
        sent["competency_framework"], dict
    )

    assert sent["competency_framework"] == framework()


def test_cloud_competency_retrieval(
    client, cloud_competency_service
):
    jobs_path, job_path, cloud, record = (
        cloud_competency_service
    )

    response = client.get(jobs_path)

    assert response.status_code == 200

    assert (
        response.json()[0]["competency_framework"]
        == framework()
    )

    columns = cloud.call_args.kwargs["params"]["select"]

    assert "competency_framework" in columns.split(",")


@pytest.mark.parametrize("action", [
    "replace",
    "clear",
    "unrelated",
])
def test_cloud_competency_update(
    client, cloud_competency_service, action
):
    jobs_path, job_path, cloud, record = (
        cloud_competency_service
    )

    if action == "replace":
        updated = framework()
        updated["competencies"][0]["weight"] = 70
        updated["competencies"][1]["weight"] = 30

        payload = {"competency_framework": updated}
        expected = updated

    elif action == "clear":
        payload = {"competency_framework": None}
        expected = None

    else:
        payload = {"location": "Abu Dhabi"}
        expected = framework()

    response = client.patch(
        job_path,
        json=payload,
    )

    assert response.status_code == 200

    assert (
        response.json()["competency_framework"]
        == expected
    )

    assert cloud.call_args.kwargs["json"] == payload


def test_cloud_invalid_competency_update(
    client, cloud_competency_service
):
    jobs_path, job_path, cloud, record = (
        cloud_competency_service
    )

    invalid = framework()
    invalid["competencies"][0]["weight"] = 10

    response = client.patch(
        job_path,
        json={"competency_framework": invalid},
    )

    assert response.status_code == 422

    assert not any(
        call.args[0] == "PATCH"
        for call in cloud.call_args_list
    )

    assert record["competency_framework"] == framework()
