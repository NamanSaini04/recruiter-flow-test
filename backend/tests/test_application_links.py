from uuid import uuid4

import httpx
import pytest

from fastapi.testclient import TestClient


@pytest.fixture
def link_context(cloud_app, monkeypatch):
    owner = str(uuid4())
    client_id = str(uuid4())
    job_id = str(uuid4())
    application_token = str(uuid4())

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

    return {
        "app": cloud_app,
        "client": TestClient(cloud_app.app),
        "client_id": client_id,
        "job_id": job_id,
        "token": application_token,
        "path": (
            f"/clients/{client_id}/jobs/"
            f"{job_id}/application-link"
        ),
    }


def mock_rpc(
    context,
    monkeypatch,
    rpc,
    body,
    status=200,
    public=False,
):
    def fake_request(method, url, **kwargs):
        assert method == "POST"
        assert url.endswith("/rest/v1/rpc/" + rpc)

        headers = kwargs["headers"]

        if public:
            assert "Authorization" not in headers
            assert kwargs["json"] == {
                "p_token": context["token"]
            }
        else:
            assert headers["Authorization"] == (
                "Bearer test-token"
            )

            assert kwargs["json"] == {
                "p_client_id": context["client_id"],
                "p_job_id": context["job_id"],
            }

        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        context["app"].httpx,
        "request",
        fake_request,
    )


def link_record(context):
    return {
        "token": context["token"],
        "issued_at": "2026-12-20T00:00:00+00:00",
    }


def public_record():
    return {
        "title": "Data Analyst",
        "location": "Dubai",
        "department": "Analytics",
        "employment_type": "Full-time",
        "job_description": "Analyse business data.",
        "questions": [
            {
                "question_id": 1,
                "question": "Describe your Python experience.",
            },
            {
                "question_id": 2,
                "question": "Describe your SQL experience.",
            },
        ],
    }


def test_get_empty_link(link_context, monkeypatch):
    mock_rpc(
        link_context,
        monkeypatch,
        "get_application_link",
        [],
    )

    response = link_context["client"].get(
        link_context["path"]
    )

    assert response.status_code == 200

    assert response.json() == {
        "token": None,
        "issued_at": None,
    }


@pytest.mark.parametrize(
    "method,rpc",
    [
        ("GET", "get_application_link"),
        ("POST", "issue_application_link"),
    ],
)
def test_valid_link(
    link_context, monkeypatch, method, rpc
):
    record = link_record(link_context)

    mock_rpc(
        link_context,
        monkeypatch,
        rpc,
        [record],
    )

    response = link_context["client"].request(
        method,
        link_context["path"],
    )

    assert response.status_code == 200
    assert response.json() == record


def test_revoke_link(link_context, monkeypatch):
    mock_rpc(
        link_context,
        monkeypatch,
        "revoke_application_link",
        True,
    )

    response = link_context["client"].post(
        link_context["path"] + "/revoke"
    )

    assert response.status_code == 200
    assert response.json() == {"revoked": True}


@pytest.mark.parametrize(
    "body",
    [
        [],
        [{"token": "invalid", "issued_at": None}],
        [{"token": None, "issued_at": None}],
        {},
    ],
)
def test_invalid_issue_response(
    link_context, monkeypatch, body
):
    mock_rpc(
        link_context,
        monkeypatch,
        "issue_application_link",
        body,
    )

    response = link_context["client"].post(
        link_context["path"]
    )

    assert response.status_code == 502


@pytest.mark.parametrize("status", [401, 404, 409])
def test_link_errors(
    link_context, monkeypatch, status
):
    mock_rpc(
        link_context,
        monkeypatch,
        "issue_application_link",
        {
            "code": f"PT{status}",
            "message": "Internal database message.",
        },
        status=status,
    )

    response = link_context["client"].post(
        link_context["path"]
    )

    assert response.status_code == status

    assert "Internal database message" not in (
        response.text
    )


def test_public_requisition(
    link_context, monkeypatch
):
    record = public_record()

    mock_rpc(
        link_context,
        monkeypatch,
        "get_public_requisition",
        [record],
        public=True,
    )

    response = link_context["client"].get(
        "/public/requisitions/" + link_context["token"]
    )

    assert response.status_code == 200
    assert response.json() == record

    assert response.headers["cache-control"] == (
        "no-store"
    )


def test_unknown_public_link(
    link_context, monkeypatch
):
    mock_rpc(
        link_context,
        monkeypatch,
        "get_public_requisition",
        [],
        public=True,
    )

    response = link_context["client"].get(
        "/public/requisitions/" + link_context["token"]
    )

    assert response.status_code == 404


def test_invalid_token(link_context):
    response = link_context["client"].get(
        "/public/requisitions/invalid-token"
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "field",
    [
        "owner_id",
        "hiring_manager_email",
        "hiring_manager_notes",
        "competency_framework",
    ],
)
def test_private_fields_rejected(
    link_context, monkeypatch, field
):
    record = public_record()
    record[field] = "Private data"

    mock_rpc(
        link_context,
        monkeypatch,
        "get_public_requisition",
        [record],
        public=True,
    )

    response = link_context["client"].get(
        "/public/requisitions/" + link_context["token"]
    )

    assert response.status_code == 502


def test_evaluation_guidance_rejected(
    link_context, monkeypatch
):
    record = public_record()

    record["questions"][0]["evaluation_guidance"] = (
        "Recruiter-only information."
    )

    mock_rpc(
        link_context,
        monkeypatch,
        "get_public_requisition",
        [record],
        public=True,
    )

    response = link_context["client"].get(
        "/public/requisitions/" + link_context["token"]
    )

    assert response.status_code == 502


def test_invalid_question_ids(
    link_context, monkeypatch
):
    record = public_record()

    record["questions"][1]["question_id"] = 1

    mock_rpc(
        link_context,
        monkeypatch,
        "get_public_requisition",
        [record],
        public=True,
    )

    response = link_context["client"].get(
        "/public/requisitions/" + link_context["token"]
    )

    assert response.status_code == 502