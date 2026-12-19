import pytest
import httpx
from uuid import uuid4


FRAMEWORK = {
    "competencies": [
        {
            "name": "Python",
            "description": "Develop Python applications",
            "weight": 60,
        },
        {
            "name": "Machine Learning",
            "description": "Train and evaluate models",
            "weight": 40,
        },
    ]
}


@pytest.fixture
def job_path(client, auth_headers):
    response = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Approval Test Company"},
    )

    assert response.status_code == 201

    return f"/clients/{response.json()['id']}/jobs"


@pytest.fixture
def saved_job(client, auth_headers, job_path):
    response = client.post(
        job_path,
        headers=auth_headers,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            "job_description": "Develop AI applications.",
            "competency_framework": FRAMEWORK,
        },
    )

    assert response.status_code == 201

    return response.json()


def approve(client, auth_headers, job_path, job):
    return client.post(
        f"{job_path}/{job['id']}/competencies/approve",
        headers=auth_headers,
        json={
            "expected_revision": job["competency_revision"]
        },
    )


def test_owner_can_approve(
    client, auth_headers, job_path, saved_job
):
    response = approve(
        client, auth_headers, job_path, saved_job
    )

    assert response.status_code == 200

    approved = response.json()

    assert approved["competency_approved_at"] is not None
    assert approved["competency_approved_by"] is not None

    assert approved["competency_revision"] == (
        saved_job["competency_revision"]
    )

    assert approved["competency_framework"] == FRAMEWORK


def test_repeated_approval(
    client, auth_headers, job_path, saved_job
):
    first = approve(
        client, auth_headers, job_path, saved_job
    )
    second = approve(
        client, auth_headers, job_path, saved_job
    )

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json() == second.json()


def test_approval_persists(
    client, auth_headers, job_path, saved_job
):
    approved = approve(
        client, auth_headers, job_path, saved_job
    )

    assert approved.status_code == 200

    retrieved = client.get(
        job_path,
        headers=auth_headers,
    )

    assert retrieved.status_code == 200

    record = next(
        job for job in retrieved.json()
        if job["id"] == saved_job["id"]
    )

    assert record["competency_approved_at"] == (
        approved.json()["competency_approved_at"]
    )


def test_missing_framework_rejected(
    client, auth_headers, job_path
):
    created = client.post(
        job_path,
        headers=auth_headers,
        json={
            "title": "Data Analyst",
            "location": "Dubai",
        },
    )

    assert created.status_code == 201

    response = approve(
        client,
        auth_headers,
        job_path,
        created.json(),
    )

    assert response.status_code == 409


def test_outdated_revision_rejected(
    client, auth_headers, job_path, saved_job
):
    changed = client.patch(
        f"{job_path}/{saved_job['id']}",
        headers=auth_headers,
        json={
            "job_description": "Build production ML systems."
        },
    )

    assert changed.status_code == 200

    response = approve(
        client, auth_headers, job_path, saved_job
    )

    assert response.status_code == 409


def test_unauthenticated_approval_rejected(
    client, job_path, saved_job
):
    response = client.post(
        f"{job_path}/{saved_job['id']}/competencies/approve",
        json={"expected_revision": 0},
    )

    assert response.status_code == 401


def test_unknown_job_rejected(
    client, auth_headers, job_path
):
    response = client.post(
        f"{job_path}/{uuid4()}/competencies/approve",
        headers=auth_headers,
        json={"expected_revision": 0},
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"expected_revision": None},
        {"expected_revision": -1},
        {"expected_revision": True},
        {"expected_revision": "0"},
        {"expected_revision": 0.0},
        {"expected_revision": 2147483648},
        {"expected_revision": 0, "approved_by": "fake"},
    ],
)
def test_invalid_revision_rejected(
    client,
    auth_headers,
    job_path,
    saved_job,
    payload,
):
    response = client.post(
        f"{job_path}/{saved_job['id']}/competencies/approve",
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422

@pytest.mark.parametrize(
    "changes",
    [
        {"title": "Senior AI Engineer"},
        {"location": "Abu Dhabi"},
        {"department": "Engineering"},
        {"seniority_tier": "Executive"},
        {"employment_type": "Full-time"},
        {"job_description": "Develop ML pipelines."},
        {"hiring_manager_notes": "Strong Python expertise"},
        {
            "jd_requirements": {
                "must_have": ["Python"],
                "nice_to_have": [],
                "years_of_experience": [],
                "industries": [],
                "certifications": [],
                "languages": [],
            }
        },
        {
            "competency_framework": {
                "competencies": [
                    {
                        "name": "Python",
                        "description": "Develop Python applications",
                        "weight": 100,
                    }
                ]
            }
        },
        {"competency_framework": None},
    ],
)
def test_relevant_edit_invalidates_approval(
    client, auth_headers, job_path, saved_job, changes
):
    approved = approve(
        client, auth_headers, job_path, saved_job
    )

    assert approved.status_code == 200

    response = client.patch(
        f"{job_path}/{saved_job['id']}",
        headers=auth_headers,
        json=changes,
    )

    assert response.status_code == 200

    updated = response.json()

    assert updated["competency_approved_at"] is None
    assert updated["competency_approved_by"] is None

    assert updated["competency_revision"] == (
        saved_job["competency_revision"] + 1
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"hiring_manager_name": "Test Manager"},
        {"competency_framework": FRAMEWORK},
    ],
)
def test_unrelated_or_unchanged_edit_preserves_approval(
    client, auth_headers, job_path, saved_job, changes
):
    approved = approve(
        client, auth_headers, job_path, saved_job
    )

    assert approved.status_code == 200

    original = approved.json()

    response = client.patch(
        f"{job_path}/{saved_job['id']}",
        headers=auth_headers,
        json=changes,
    )

    assert response.status_code == 200

    updated = response.json()

    for field in (
        "competency_approved_at",
        "competency_approved_by",
        "competency_revision",
    ):
        assert updated[field] == original[field]


def test_changed_framework_can_be_reapproved(
    client, auth_headers, job_path, saved_job
):
    approved = approve(
        client, auth_headers, job_path, saved_job
    )

    assert approved.status_code == 200

    changed = client.patch(
        f"{job_path}/{saved_job['id']}",
        headers=auth_headers,
        json={"job_description": "Build ML pipelines."},
    )

    assert changed.status_code == 200

    updated = changed.json()

    assert updated["competency_approved_at"] is None

    reapproved = approve(
        client, auth_headers, job_path, updated
    )

    assert reapproved.status_code == 200
    assert reapproved.json()["competency_approved_at"] is not None

    assert reapproved.json()["competency_revision"] == (
        updated["competency_revision"]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"competency_revision": 999},
        {"competency_approved_by": str(uuid4())},
        {"competency_approved_at": "2026-12-19T10:00:00Z"},
    ],
)
def test_approval_metadata_cannot_be_forged(
    client, auth_headers, job_path, saved_job, changes
):
    response = client.patch(
        f"{job_path}/{saved_job['id']}",
        headers=auth_headers,
        json=changes,
    )

    assert response.status_code == 422


def test_wrong_client_rejected(
    client, auth_headers, saved_job
):
    other_client = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Other Approval Client"},
    )

    assert other_client.status_code == 201

    other_id = other_client.json()["id"]

    response = client.post(
        f"/clients/{other_id}/jobs/{saved_job['id']}"
        "/competencies/approve",
        headers=auth_headers,
        json={
            "expected_revision":
                saved_job["competency_revision"]
        },
    )

    assert response.status_code == 404


def test_other_owner_cannot_approve(
    client,
    auth_headers,
    job_path,
    saved_job,
    local_app,
    monkeypatch,
):
    another_owner = str(uuid4())

    monkeypatch.setitem(
        local_app.app.dependency_overrides,
        local_app.identity,
        lambda: (another_owner, "test-token"),
    )

    response = approve(
        client, auth_headers, job_path, saved_job
    )

    assert response.status_code == 404

@pytest.fixture
def cloud_approval(local_app, monkeypatch):
    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())
    token = "test-user-token"

    record = {
        "id": job_id,
        "client_id": client_id,
        "owner_id": owner,
        "status": "Draft",
        "competency_framework": FRAMEWORK,
        "competency_revision": 2,
        "competency_approved_at": "2026-12-19T10:00:00Z",
        "competency_approved_by": owner,
    }

    state = {
        "response": httpx.Response(200, json=[record]),
        "record": record,
        "path": (
            f"/clients/{client_id}/jobs/{job_id}"
            "/competencies/approve"
        ),
        "calls": [],
    }

    monkeypatch.setattr(local_app, "LOCAL", False)
    monkeypatch.setattr(
        local_app, "BASE", "https://example.test", raising=False
    )
    monkeypatch.setattr(
        local_app, "KEY", "test-key", raising=False
    )

    monkeypatch.setitem(
        local_app.app.dependency_overrides,
        local_app.identity,
        lambda: (owner, token),
    )

    def check_access(requested_client, user):
        assert str(requested_client) == client_id
        assert user == (owner, token)

    monkeypatch.setattr(
        local_app, "client_access", check_access
    )

    def mock_request(method, url, **kwargs):
        assert method == "POST"

        assert url == (
            "https://example.test/rest/v1/rpc/"
            "approve_competency_framework"
        )

        assert kwargs["headers"]["Authorization"] == (
            f"Bearer {token}"
        )

        assert kwargs["json"] == {
            "p_client_id": client_id,
            "p_job_id": job_id,
            "p_expected_revision": 2,
        }

        state["calls"].append(kwargs)

        result = state["response"]

        if isinstance(result, Exception):
            raise result

        return result

    monkeypatch.setattr(
        local_app.httpx,
        "request",
        mock_request,
    )

    return state


def test_cloud_approval_succeeds(client, cloud_approval):
    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == 200
    assert response.json() == cloud_approval["record"]
    assert len(cloud_approval["calls"]) == 1


@pytest.mark.parametrize(
    "upstream_status,code,message,expected_status",
    [
        (401, "PT401", "Authentication required.", 401),
        (404, "PT404", "Requisition unavailable.", 404),
        (409, "PT409", "Framework changed. Review it again.", 409),
        (409, "PT409", "A valid competency framework is required.", 409),
        (422, "PT422", "Invalid competency revision.", 422),
        (404, "PGRST202", "Function missing.", 502),
        (403, "42501", "Permission denied.", 403),
        (429, "RATE_LIMIT", "Too many requests.", 429),
    ],
)
def test_cloud_error_handling(
    client,
    cloud_approval,
    upstream_status,
    code,
    message,
    expected_status,
):
    cloud_approval["response"] = httpx.Response(
        upstream_status,
        json={"code": code, "message": message},
    )

    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == expected_status

    if code == "PT409":
        assert response.json()["detail"] == message


@pytest.mark.parametrize(
    "invalid_response",
    [None, [], {}, [{}]],
)
def test_cloud_rejects_invalid_response(
    client, cloud_approval, invalid_response
):
    cloud_approval["response"] = httpx.Response(
        200,
        json=invalid_response,
    )

    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == 502


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", str(uuid4())),
        ("owner_id", str(uuid4())),
        ("client_id", str(uuid4())),
        ("competency_revision", 99),
        ("competency_approved_by", str(uuid4())),
        ("competency_approved_at", None),
        ("status", "Active"),
        ("competency_framework", None),
    ],
)
def test_cloud_rejects_invalid_approval_metadata(
    client, cloud_approval, field, value
):
    record = {
        **cloud_approval["record"],
        field: value,
    }

    cloud_approval["response"] = httpx.Response(
        200,
        json=[record],
    )

    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == 502


def test_cloud_network_failure(client, cloud_approval):
    cloud_approval["response"] = httpx.RequestError(
        "Simulated connection failure"
    )

    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == 503


def test_cloud_invalid_json(client, cloud_approval):
    cloud_approval["response"] = httpx.Response(
        200,
        content=b"Not valid JSON",
    )

    response = client.post(
        cloud_approval["path"],
        json={"expected_revision": 2},
    )

    assert response.status_code == 502