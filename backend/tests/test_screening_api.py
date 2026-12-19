import pytest

from uuid import uuid4
from unittest.mock import MagicMock
import httpx

from copy import deepcopy
from fastapi.testclient import TestClient

FRAMEWORK = {
    "competencies": [
        {
            "name": "Python",
            "description": "Python programming proficiency",
            "weight": 60,
        },
        {
            "name": "SQL",
            "description": "Database querying skills",
            "weight": 40,
        },
    ]
}


QUESTIONNAIRE = {
    "questions": [
        {
            "competency_name": "Python",
            "question": "Describe a Python project you worked on.",
            "evaluation_guidance": "Look for practical programming evidence.",
        },
        {
            "competency_name": "SQL",
            "question": "Describe your experience writing SQL queries.",
            "evaluation_guidance": "Look for relevant database experience.",
        },
    ]
}


@pytest.fixture
def screening_job(client, auth_headers):
    parent = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Screening Test Client"},
    )

    assert parent.status_code == 201

    client_id = parent.json()["id"]

    created = client.post(
        f"/clients/{client_id}/jobs",
        headers=auth_headers,
        json={
            "title": "Data Engineer",
            "location": "Dubai",
            "job_description": (
                "Build data pipelines using Python and SQL."
            ),
            "competency_framework": FRAMEWORK,
        },
    )

    assert created.status_code == 201

    job = created.json()

    base = f"/clients/{client_id}/jobs/{job['id']}"

    return {
        "client_id": client_id,
        "job_id": job["id"],
        "base": base,
        "path": base + "/screening-questionnaire/generate",
        "revision": job["competency_revision"],
    }


@pytest.fixture
def approved_job(client, auth_headers, screening_job):
    response = client.post(
        screening_job["base"] + "/competencies/approve",
        headers=auth_headers,
        json={
            "expected_revision": screening_job["revision"]
        },
    )

    assert response.status_code == 200
    assert response.json()["competency_approved_at"]

    return screening_job


@pytest.fixture
def mock_generator(local_app, monkeypatch):
    monkeypatch.setenv("SCREENING_AI_ENABLED", "true")

    generator = MagicMock(
        return_value=local_app.ScreeningQuestionnaire.model_validate(
            QUESTIONNAIRE
        )
    )

    monkeypatch.setattr(
        local_app,
        "generate_screening_questionnaire",
        generator,
    )

    return generator


def test_successful_generation(
    client,
    auth_headers,
    approved_job,
    mock_generator,
):
    listing = f"/clients/{approved_job['client_id']}/jobs"

    before = client.get(
        listing,
        headers=auth_headers,
    ).json()

    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 200

    assert response.json() == {
        "competency_revision": approved_job["revision"],
        "questionnaire": QUESTIONNAIRE,
    }

    mock_generator.assert_called_once()

    generation_input = mock_generator.call_args.args[0]

    assert generation_input.title == "Data Engineer"

    assert (
        generation_input.competency_framework.model_dump()
        == FRAMEWORK
    )

    after = client.get(
        listing,
        headers=auth_headers,
    ).json()

    assert before == after


def test_unapproved_framework_rejected(
    client,
    auth_headers,
    screening_job,
    mock_generator,
):
    response = client.post(
        screening_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": screening_job["revision"]
        },
    )

    assert response.status_code == 409
    mock_generator.assert_not_called()


@pytest.mark.parametrize("enabled", [None, "false"])
def test_disabled_generation(
    client,
    auth_headers,
    approved_job,
    mock_generator,
    monkeypatch,
    enabled,
):
    if enabled is None:
        monkeypatch.delenv(
            "SCREENING_AI_ENABLED",
            raising=False,
        )
    else:
        monkeypatch.setenv(
            "SCREENING_AI_ENABLED",
            enabled,
        )

    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 503
    mock_generator.assert_not_called()


def test_unauthenticated_request(
    client,
    approved_job,
    mock_generator,
):
    response = client.post(
        approved_job["path"],
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 401
    mock_generator.assert_not_called()


def test_nonexistent_client(
    client,
    auth_headers,
    approved_job,
    mock_generator,
):
    path = (
        f"/clients/{uuid4()}/jobs/"
        f"{approved_job['job_id']}/"
        "screening-questionnaire/generate"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 404
    mock_generator.assert_not_called()


def test_nonexistent_job(
    client,
    auth_headers,
    approved_job,
    mock_generator,
):
    path = (
        f"/clients/{approved_job['client_id']}/jobs/"
        f"{uuid4()}/screening-questionnaire/generate"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 404
    mock_generator.assert_not_called()


def test_wrong_client_rejected(
    client,
    auth_headers,
    approved_job,
    mock_generator,
):
    other = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Another Client"},
    )

    assert other.status_code == 201

    other_id = other.json()["id"]

    path = (
        f"/clients/{other_id}/jobs/"
        f"{approved_job['job_id']}/"
        "screening-questionnaire/generate"
    )

    response = client.post(
        path,
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 404
    mock_generator.assert_not_called()


def test_stale_revision(
    client,
    auth_headers,
    approved_job,
    mock_generator,
):
    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"] + 1
        },
    )

    assert response.status_code == 409
    mock_generator.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"expected_revision": -1},
        {"expected_revision": 2147483648},
        {"expected_revision": True},
        {"expected_revision": "0"},
        {"expected_revision": 0.0},
        {"expected_revision": None},
        {
            "expected_revision": 0,
            "competency_framework": FRAMEWORK,
        },
        {
            "expected_revision": 0,
            "competency_approved_by": "fake-user",
        },
    ],
)
def test_invalid_request(
    client,
    auth_headers,
    approved_job,
    mock_generator,
    payload,
):
    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422
    mock_generator.assert_not_called()


def test_provider_failure(
    client,
    auth_headers,
    approved_job,
    mock_generator,
    local_app,
):
    mock_generator.side_effect = (
        local_app.ScreeningGenerationError(
            "Private upstream error"
        )
    )

    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 503
    assert "Private upstream error" not in response.text


def test_framework_changes_during_generation(
    client,
    auth_headers,
    approved_job,
    mock_generator,
    local_app,
):
    def change_requisition(_):
        updated = client.patch(
            approved_job["base"],
            headers=auth_headers,
            json={"title": "Senior Data Engineer"},
        )

        assert updated.status_code == 200

        return local_app.ScreeningQuestionnaire.model_validate(
            QUESTIONNAIRE
        )

    mock_generator.side_effect = change_requisition

    response = client.post(
        approved_job["path"],
        headers=auth_headers,
        json={
            "expected_revision": approved_job["revision"]
        },
    )

    assert response.status_code == 409
    mock_generator.assert_called_once()

@pytest.mark.parametrize(
    ("case", "expected_status", "expected_reads", "ai_calls"),
    [
        ("success", 200, 2, 1),
        ("foreign_account", 404, 0, 0),
        ("wrong_owner", 404, 1, 0),
        ("wrong_client", 404, 1, 0),
        ("missing_job", 404, 1, 0),
        ("malformed_response", 502, 1, 0),
        ("invalid_framework", 409, 1, 0),
        ("non_draft", 409, 1, 0),
        ("stale_after_generation", 409, 2, 1),
        ("changed_after_generation", 409, 2, 1),
    ],
)
def test_cloud_screening_generation(
    cloud_app,
    monkeypatch,
    case,
    expected_status,
    expected_reads,
    ai_calls,
):
    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())

    authenticated_owner = (
        str(uuid4())
        if case == "foreign_account"
        else owner
    )

    record = {
        "id": job_id,
        "client_id": client_id,
        "owner_id": owner,
        "status": "Draft",
        "title": "Data Engineer",
        "job_description": "Python and SQL skills required.",
        "hiring_manager_notes": None,
        "jd_requirements": None,
        "competency_framework": FRAMEWORK,
        "competency_approved_at": "2026-12-19T10:00:00Z",
        "competency_approved_by": owner,
        "competency_revision": 3,
    }

    reads = []

    def respond(method, url, **kwargs):
        assert method == "GET"

        assert (
            kwargs["headers"]["Authorization"]
            == "Bearer test-token"
        )

        if url.endswith("/auth/v1/user"):
            return httpx.Response(
                200,
                json={"id": authenticated_owner},
            )

        params = kwargs["params"]

        assert (
            params["owner_id"]
            == "eq." + authenticated_owner
        )

        if url.endswith("/rest/v1/talent_clients"):
            assert params["id"] == "eq." + client_id

            if authenticated_owner != owner:
                return httpx.Response(200, json=[])

            return httpx.Response(
                200,
                json=[{"id": client_id}],
            )

        assert url.endswith("/rest/v1/talent_roles")

        assert params["id"] == "eq." + job_id
        assert params["client_id"] == "eq." + client_id

        reads.append(params)

        current = deepcopy(record)

        if case == "wrong_owner":
            current["owner_id"] = str(uuid4())

        elif case == "wrong_client":
            current["client_id"] = str(uuid4())

        elif case == "missing_job":
            return httpx.Response(200, json=[])

        elif case == "malformed_response":
            return httpx.Response(
                200,
                json={"unexpected": "response"},
            )

        elif case == "invalid_framework":
            current["competency_framework"] = None

        elif case == "non_draft":
            current["status"] = "Active"

        elif (
            case == "stale_after_generation"
            and len(reads) == 2
        ):
            current["competency_revision"] = 4
            current["competency_approved_at"] = None
            current["competency_approved_by"] = None

        elif (
            case == "changed_after_generation"
            and len(reads) == 2
        ):
            current["title"] = "Senior Data Engineer"

        return httpx.Response(
            200,
            json=[current],
        )

    monkeypatch.setattr(
        cloud_app.httpx,
        "request",
        respond,
    )

    monkeypatch.setenv(
        "SCREENING_AI_ENABLED",
        "true",
    )

    generator = MagicMock(
        return_value=(
            cloud_app.ScreeningQuestionnaire.model_validate(
                QUESTIONNAIRE
            )
        )
    )

    monkeypatch.setattr(
        cloud_app,
        "generate_screening_questionnaire",
        generator,
    )

    path = (
        f"/clients/{client_id}/jobs/{job_id}/"
        "screening-questionnaire/generate"
    )

    with TestClient(cloud_app.app) as test_client:
        response = test_client.post(
            path,
            headers={
                "Authorization": "Bearer test-token"
            },
            json={"expected_revision": 3},
        )

    assert response.status_code == expected_status
    assert len(reads) == expected_reads
    assert generator.call_count == ai_calls

    if case == "success":
        assert response.json() == {
            "competency_revision": 3,
            "questionnaire": QUESTIONNAIRE,
        }

def screening_save_path(job):
    return job["base"] + "/screening-questionnaire/save"


def screening_save_payload(
    job,
    revision=0,
    questionnaire=None,
):
    from copy import deepcopy

    return {
        "expected_competency_revision": job["revision"],
        "expected_screening_revision": revision,
        "questionnaire": deepcopy(
            QUESTIONNAIRE
            if questionnaire is None
            else questionnaire
        ),
    }


def read_screening_job(client, headers, job):
    response = client.get(
        f"/clients/{job['client_id']}/jobs",
        headers=headers,
    )

    assert response.status_code == 200

    return next(
        record
        for record in response.json()
        if record["id"] == job["job_id"]
    )


def test_screening_persistence_defaults(
    client, auth_headers, screening_job
):
    record = read_screening_job(
        client, auth_headers, screening_job
    )

    assert record["screening_questionnaire"] is None
    assert record["screening_competency_revision"] is None
    assert record["screening_revision"] == 0
    assert record["screening_approved_at"] is None
    assert record["screening_approved_by"] is None


def test_screening_save_and_retrieve(
    client, auth_headers, approved_job
):
    response = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert response.status_code == 200

    saved = response.json()

    assert saved["screening_questionnaire"] == QUESTIONNAIRE
    assert saved["screening_revision"] == 1
    assert (
        saved["screening_competency_revision"]
        == approved_job["revision"]
    )
    assert saved["screening_approved_at"] is None
    assert saved["screening_approved_by"] is None

    loaded = read_screening_job(
        client, auth_headers, approved_job
    )

    assert loaded["screening_questionnaire"] == QUESTIONNAIRE
    assert loaded["screening_revision"] == 1


def test_screening_edit_increments_revision(
    client, auth_headers, approved_job
):
    path = screening_save_path(approved_job)

    first = client.post(
        path,
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert first.status_code == 200

    payload = screening_save_payload(
        approved_job, revision=1
    )

    payload["questionnaire"]["questions"][0]["question"] = (
        "Explain a challenging Python project."
    )

    second = client.post(
        path,
        headers=auth_headers,
        json=payload,
    )

    assert second.status_code == 200
    assert second.json()["screening_revision"] == 2

    loaded = read_screening_job(
        client, auth_headers, approved_job
    )

    assert (
        loaded["screening_questionnaire"]
        == payload["questionnaire"]
    )


def test_screening_unchanged_save_preserves_revision(
    client, auth_headers, approved_job
):
    path = screening_save_path(approved_job)

    first = client.post(
        path,
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert first.status_code == 200

    second = client.post(
        path,
        headers=auth_headers,
        json=screening_save_payload(
            approved_job, revision=1
        ),
    )

    assert second.status_code == 200
    assert second.json()["screening_revision"] == 1


def test_screening_stale_revision_rejected(
    client, auth_headers, approved_job
):
    path = screening_save_path(approved_job)

    first = client.post(
        path,
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert first.status_code == 200

    payload = screening_save_payload(
        approved_job, revision=0
    )

    payload["questionnaire"]["questions"][0]["question"] = (
        "Describe your Python experience."
    )

    second = client.post(
        path,
        headers=auth_headers,
        json=payload,
    )

    assert second.status_code == 409

    loaded = read_screening_job(
        client, auth_headers, approved_job
    )

    assert loaded["screening_revision"] == 1
    assert loaded["screening_questionnaire"] == QUESTIONNAIRE


def test_screening_save_requires_competency_approval(
    client, auth_headers, screening_job
):
    response = client.post(
        screening_save_path(screening_job),
        headers=auth_headers,
        json=screening_save_payload(screening_job),
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "case",
    ["unknown_competency", "missing_competency"],
)
def test_screening_save_requires_competency_coverage(
    client, auth_headers, approved_job, case
):
    payload = screening_save_payload(approved_job)

    questions = payload["questionnaire"]["questions"]

    if case == "unknown_competency":
        questions[0]["competency_name"] = "Unrelated Skill"

    else:
        questions.pop()

    response = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422


def test_screening_save_rejects_changed_framework(
    client, auth_headers, approved_job
):
    response = client.patch(
        approved_job["base"],
        headers=auth_headers,
        json={"title": "Senior Data Engineer"},
    )

    assert response.status_code == 200

    result = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert result.status_code == 409


def test_screening_unrelated_edit_preserves_questionnaire(
    client, auth_headers, approved_job
):
    saved = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=screening_save_payload(approved_job),
    )

    assert saved.status_code == 200

    updated = client.patch(
        approved_job["base"],
        headers=auth_headers,
        json={"hiring_manager_name": "Test Manager"},
    )

    assert updated.status_code == 200

    loaded = read_screening_job(
        client, auth_headers, approved_job
    )

    assert loaded["screening_questionnaire"] == QUESTIONNAIRE
    assert loaded["screening_revision"] == 1
    assert loaded["competency_approved_at"] is not None


def test_screening_save_requires_authentication(
    client, approved_job
):
    response = client.post(
        screening_save_path(approved_job),
        json=screening_save_payload(approved_job),
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "field, value",
    [
        ("expected_screening_revision", -1),
        ("expected_screening_revision", True),
        ("expected_competency_revision", -1),
    ],
)
def test_screening_save_rejects_invalid_revision(
    client, auth_headers, approved_job, field, value
):
    payload = screening_save_payload(approved_job)
    payload[field] = value

    response = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422


def test_screening_save_rejects_forged_approval(
    client, auth_headers, approved_job
):
    payload = screening_save_payload(approved_job)

    payload["screening_approved_by"] = "fake-user"

    response = client.post(
        screening_save_path(approved_job),
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422

@pytest.fixture
def screening_cloud_save(cloud_app, monkeypatch):
    from uuid import uuid4
    from copy import deepcopy
    from unittest.mock import MagicMock

    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())
    token = "screening-test-token"

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (owner, token),
    )

    upstream = MagicMock()

    monkeypatch.setattr(
        cloud_app.httpx,
        "request",
        upstream,
    )

    record = {
        "id": job_id,
        "client_id": client_id,
        "owner_id": owner,
        "status": "Draft",
        "competency_framework": deepcopy(FRAMEWORK),
        "competency_revision": 3,
        "competency_approved_at": "2026-12-19T10:00:00Z",
        "competency_approved_by": owner,
        "screening_questionnaire": deepcopy(QUESTIONNAIRE),
        "screening_competency_revision": 3,
        "screening_revision": 1,
        "screening_approved_at": None,
        "screening_approved_by": None,
    }

    return {
        "client": TestClient(cloud_app.app),
        "upstream": upstream,
        "owner": owner,
        "token": token,
        "client_id": client_id,
        "job_id": job_id,
        "record": record,
        "path": (
            f"/clients/{client_id}/jobs/{job_id}"
            "/screening-questionnaire/save"
        ),
        "payload": {
            "expected_competency_revision": 3,
            "expected_screening_revision": 0,
            "questionnaire": deepcopy(QUESTIONNAIRE),
        },
    }


def mock_screening_save_response(
    context, status, body
):
    context["upstream"].side_effect = [
        httpx.Response(
            200,
            json=[{"id": context["client_id"]}],
        ),
        httpx.Response(status, json=body),
    ]


def test_cloud_screening_save_success(
    screening_cloud_save,
):
    context = screening_cloud_save

    mock_screening_save_response(
        context, 200, [context["record"]]
    )

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )

    assert response.status_code == 200
    assert response.json() == context["record"]

    args, kwargs = context["upstream"].call_args

    assert args[0] == "POST"
    assert args[1].endswith(
        "/rest/v1/rpc/save_screening_questionnaire"
    )

    assert kwargs["headers"]["Authorization"] == (
        f"Bearer {context['token']}"
    )

    assert kwargs["json"] == {
        "p_client_id": context["client_id"],
        "p_job_id": context["job_id"],
        "p_expected_competency_revision": 3,
        "p_expected_screening_revision": 0,
        "p_questionnaire": QUESTIONNAIRE,
    }


def test_cloud_screening_unchanged_save(
    screening_cloud_save,
):
    context = screening_cloud_save

    context["payload"]["expected_screening_revision"] = 1

    mock_screening_save_response(
        context, 200, [context["record"]]
    )

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )

    assert response.status_code == 200
    assert response.json()["screening_revision"] == 1


@pytest.mark.parametrize(
    "status",
    [401, 404, 409, 422],
)
def test_cloud_screening_rpc_errors(
    screening_cloud_save, status
):
    context = screening_cloud_save

    mock_screening_save_response(
        context,
        status,
        {
            "code": f"PT{status}",
            "message": "Internal database information",
        },
    )

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )

    assert response.status_code == status
    assert (
        "Internal database information"
        not in response.text
    )


def test_cloud_screening_unexpected_error_code(
    screening_cloud_save,
):
    context = screening_cloud_save

    mock_screening_save_response(
        context,
        422,
        {
            "code": "unexpected_error",
            "message": "Private internal information",
        },
    )

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )

    assert response.status_code == 502
    assert (
        "Private internal information"
        not in response.text
    )


@pytest.mark.parametrize(
    "case",
    [
        "not_list",
        "empty_list",
        "multiple_records",
        "wrong_owner",
        "wrong_competency_revision",
        "wrong_screening_revision",
        "wrong_questionnaire",
        "forged_approval",
    ],
)
def test_cloud_screening_invalid_response(
    screening_cloud_save, case
):
    from copy import deepcopy

    context = screening_cloud_save
    record = deepcopy(context["record"])

    body = [record]

    if case == "not_list":
        body = record

    elif case == "empty_list":
        body = []

    elif case == "multiple_records":
        body = [record, record]

    elif case == "wrong_owner":
        record["owner_id"] = "another-user"

    elif case == "wrong_competency_revision":
        record["competency_revision"] = 2

    elif case == "wrong_screening_revision":
        record["screening_revision"] = 99

    elif case == "wrong_questionnaire":
        record["screening_questionnaire"] = None

    elif case == "forged_approval":
        record["screening_approved_at"] = (
            "2026-12-19T10:00:00Z"
        )
        record["screening_approved_by"] = context["owner"]

    mock_screening_save_response(
        context, 200, body
    )

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )

    assert response.status_code == 502


def test_cloud_screening_database_unavailable(
    screening_cloud_save,
):
    context = screening_cloud_save

    context["upstream"].side_effect = [
        httpx.Response(
            200,
            json=[{"id": context["client_id"]}],
        ),
        httpx.ConnectError(
            "Database unavailable"
        ),
    ]

    response = context["client"].post(
        context["path"],
        json=context["payload"],
    )


def transition_payload(job, revision=0):
    return {
        "expected_competency_revision": job["revision"],
        "expected_screening_revision": revision,
    }


def test_screening_approval_and_activation_workflow(
    client, auth_headers, approved_job
):
    job = approved_job

    approve_path = (
        job["base"] + "/screening-questionnaire/approve"
    )

    activate_path = job["base"] + "/activate"

    # No questionnaire has been saved yet.

    response = client.post(
        approve_path,
        headers=auth_headers,
        json=transition_payload(job),
    )

    assert response.status_code == 409

    # Save a valid questionnaire.

    response = client.post(
        screening_save_path(job),
        headers=auth_headers,
        json=screening_save_payload(job),
    )

    assert response.status_code == 200
    assert response.json()["screening_revision"] == 1

    # Activation requires screening approval.

    response = client.post(
        activate_path,
        headers=auth_headers,
        json=transition_payload(job, 1),
    )

    assert response.status_code == 409

    # Stale approval is rejected.

    response = client.post(
        approve_path,
        headers=auth_headers,
        json=transition_payload(job, 0),
    )

    assert response.status_code == 409

    # Approve the saved questionnaire.

    response = client.post(
        approve_path,
        headers=auth_headers,
        json=transition_payload(job, 1),
    )

    assert response.status_code == 200

    approved = response.json()

    assert approved["status"] == "Draft"
    assert approved["screening_approved_at"]
    assert approved["screening_approved_by"] == approved["owner_id"]

    # Repeated approval preserves metadata.

    response = client.post(
        approve_path,
        headers=auth_headers,
        json=transition_payload(job, 1),
    )

    assert response.status_code == 200
    assert response.json() == approved

    # Editing the questionnaire invalidates approval.

    edited = screening_save_payload(job, revision=1)

    edited["questionnaire"]["questions"][0]["question"] = (
        "Describe your experience analysing datasets with Python."
    )

    response = client.post(
        screening_save_path(job),
        headers=auth_headers,
        json=edited,
    )

    assert response.status_code == 200
    assert response.json()["screening_revision"] == 2
    assert response.json()["screening_approved_at"] is None
    assert response.json()["screening_approved_by"] is None

    # Activation must fail until reapproval.

    response = client.post(
        activate_path,
        headers=auth_headers,
        json=transition_payload(job, 2),
    )

    assert response.status_code == 409

    # Reapprove the edited questionnaire.

    response = client.post(
        approve_path,
        headers=auth_headers,
        json=transition_payload(job, 2),
    )

    assert response.status_code == 200

    # Activate the requisition.

    response = client.post(
        activate_path,
        headers=auth_headers,
        json=transition_payload(job, 2),
    )

    assert response.status_code == 200

    activated = response.json()

    assert activated["status"] == "Active"
    assert activated["screening_approved_at"]
    assert activated["screening_revision"] == 2

    # Repeated activation is idempotent.

    response = client.post(
        activate_path,
        headers=auth_headers,
        json=transition_payload(job, 2),
    )

    assert response.status_code == 200
    assert response.json() == activated

    # Active questionnaires cannot be edited.

    response = client.post(
        screening_save_path(job),
        headers=auth_headers,
        json=screening_save_payload(job, revision=2),
    )

    assert response.status_code == 409

    # The active status persists.

    saved = read_screening_job(
        client, auth_headers, job
    )

    assert saved["status"] == "Active"


@pytest.mark.parametrize(
    "suffix",
    [
        "/screening-questionnaire/approve",
        "/activate",
    ],
)
def test_screening_transitions_require_authentication(
    client, approved_job, suffix
):
    response = client.post(
        approved_job["base"] + suffix,
        json=transition_payload(approved_job),
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "suffix",
    [
        "/screening-questionnaire/approve",
        "/activate",
    ],
)
@pytest.mark.parametrize(
    "invalid",
    [-1, True, "1", None, 2147483648],
)
def test_screening_transition_rejects_invalid_revision(
    client, auth_headers, approved_job, suffix, invalid
):
    payload = transition_payload(approved_job)

    payload["expected_screening_revision"] = invalid

    response = client.post(
        approved_job["base"] + suffix,
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "suffix",
    [
        "/screening-questionnaire/approve",
        "/activate",
    ],
)
def test_screening_transition_rejects_forged_fields(
    client, auth_headers, approved_job, suffix
):
    payload = transition_payload(approved_job)

    payload["status"] = "Active"

    response = client.post(
        approved_job["base"] + suffix,
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422



@pytest.fixture
def screening_transition_cloud(cloud_app, monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient

    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (owner, "test-token"),
    )

    monkeypatch.setattr(
        cloud_app,
        "client_access",
        lambda *args: None,
    )

    record = {
        "id": job_id,
        "client_id": client_id,
        "owner_id": owner,
        "status": "Draft",
        "competency_revision": 0,
        "competency_framework": FRAMEWORK,
        "competency_approved_at": "2026-12-20T00:00:00+00:00",
        "competency_approved_by": owner,
        "screening_questionnaire": QUESTIONNAIRE,
        "screening_competency_revision": 0,
        "screening_revision": 1,
        "screening_approved_at": "2026-12-20T00:10:00+00:00",
        "screening_approved_by": owner,
    }

    with TestClient(cloud_app.app) as api_client:
        yield {
            "app": cloud_app,
            "client": api_client,
            "record": record,
            "base": f"/clients/{client_id}/jobs/{job_id}",
            "payload": {
                "expected_competency_revision": 0,
                "expected_screening_revision": 1,
            },
        }


@pytest.mark.parametrize(
    "suffix,rpc,status",
    [
        (
            "/screening-questionnaire/approve",
            "approve_screening_questionnaire",
            "Draft",
        ),
        (
            "/activate",
            "activate_requisition",
            "Active",
        ),
    ],
)
def test_screening_transition_cloud_success(
    screening_transition_cloud,
    monkeypatch,
    suffix,
    rpc,
    status,
):
    context = screening_transition_cloud

    record = {
        **context["record"],
        "status": status,
    }

    def fake_request(method, url, **kwargs):
        assert method == "POST"
        assert url.endswith("/rest/v1/rpc/" + rpc)

        assert (
            kwargs["headers"]["Authorization"]
            == "Bearer test-token"
        )

        assert kwargs["json"] == {
            "p_client_id": record["client_id"],
            "p_job_id": record["id"],
            "p_expected_competency_revision": 0,
            "p_expected_screening_revision": 1,
        }

        return context["app"].httpx.Response(
            200,
            json=[record],
        )

    monkeypatch.setattr(
        context["app"].httpx,
        "request",
        fake_request,
    )

    response = context["client"].post(
        context["base"] + suffix,
        json=context["payload"],
    )

    assert response.status_code == 200
    assert response.json() == record


@pytest.mark.parametrize(
    "suffix",
    [
        "/screening-questionnaire/approve",
        "/activate",
    ],
)
@pytest.mark.parametrize(
    "status",
    [401, 404, 409, 422],
)
def test_screening_transition_cloud_errors(
    screening_transition_cloud,
    monkeypatch,
    suffix,
    status,
):
    context = screening_transition_cloud

    monkeypatch.setattr(
        context["app"].httpx,
        "request",
        lambda *args, **kwargs:
            context["app"].httpx.Response(
                status,
                json={
                    "code": f"PT{status}",
                    "message": "Internal database details",
                },
            ),
    )

    response = context["client"].post(
        context["base"] + suffix,
        json=context["payload"],
    )

    assert response.status_code == status

    assert "Internal database details" not in response.text


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "wrong-owner"),
        ("screening_revision", 99),
        ("screening_competency_revision", 99),
        ("screening_approved_at", "invalid-date"),
        ("screening_approved_by", "wrong-owner"),
        ("screening_questionnaire", None),
        ("status", "Draft"),
    ],
)
def test_activation_rejects_invalid_cloud_metadata(
    screening_transition_cloud,
    monkeypatch,
    field,
    value,
):
    context = screening_transition_cloud

    record = {
        **context["record"],
        "status": "Active",
        field: value,
    }

    monkeypatch.setattr(
        context["app"].httpx,
        "request",
        lambda *args, **kwargs:
            context["app"].httpx.Response(
                200,
                json=[record],
            ),
    )

    response = context["client"].post(
        context["base"] + "/activate",
        json=context["payload"],
    )

    assert response.status_code == 502
