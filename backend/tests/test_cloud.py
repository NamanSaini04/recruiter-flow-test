"""Test cloud response translation using stub HTTP responses."""
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(("upstream", "expected"), [
    (401, 401), (403, 401), (429, 429), (500, 502),
])
def test_failed_identity_response(cloud_app, monkeypatch, upstream, expected):
    mocked = Mock(return_value=httpx.Response(upstream, json={}))
    monkeypatch.setattr(cloud_app.httpx, "request", mocked)
    with TestClient(cloud_app.app) as client:
        r = client.get("/clients", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == expected
    assert mocked.call_args.args[0:2] == ("GET", "https://supabase.example.test/auth/v1/user")


def test_timeout_returns_503(cloud_app, monkeypatch):
    mocked = Mock(side_effect=httpx.ReadTimeout("simulated timeout"))
    monkeypatch.setattr(cloud_app.httpx, "request", mocked)
    with TestClient(cloud_app.app) as client:
        r = client.get("/clients", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 503


def test_cloud_create_passes_verified_owner_and_token(cloud_app, monkeypatch):
    owner = "0a9c9000-0000-4000-8000-000000000001"
    def respond(method, url, **kwargs):
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id": owner})
        assert method == "POST"
        assert url.endswith("/rest/v1/talent_clients")
        assert kwargs["headers"]["Authorization"] == "Bearer test-token"
        assert kwargs["headers"]["Prefer"] == "return=representation"
        assert kwargs["json"]["owner_id"] == owner
        return httpx.Response(201, json=[kwargs["json"]])
    monkeypatch.setattr(cloud_app.httpx, "request", respond)
    with TestClient(cloud_app.app) as client:
        r = client.post("/clients", headers={"Authorization": "Bearer test-token"},
                        json={"name": "Test", "owner_id": "forged-owner"})
    assert r.status_code == 201
    assert r.json()["owner_id"] == owner


def test_cloud_duplicate_conflict(cloud_app, monkeypatch):
    mock = Mock(side_effect=[httpx.Response(200, json={"id": "test-owner"}),
                             httpx.Response(409, json={})])
    monkeypatch.setattr(cloud_app.httpx, "request", mock)
    with TestClient(cloud_app.app) as client:
        r = client.post("/clients", headers={"Authorization": "Bearer test-token"}, json={"name": "Test"})
    assert r.status_code == 409


def test_malformed_success_is_controlled(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(return_value=httpx.Response(200, text="not JSON")))
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.get("/clients", headers={"Authorization": "Bearer test-token"})
    assert response.status_code == 502


def test_empty_insert_is_controlled(cloud_app, monkeypatch):
    mock = Mock(side_effect=[httpx.Response(200, json={"id": "test-owner"}),
                             httpx.Response(201, json=[])])
    monkeypatch.setattr(cloud_app.httpx, "request", mock)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post("/clients", headers={"Authorization": "Bearer test-token"}, json={"name": "Test"})
    assert response.status_code == 502


def test_cloud_updates_requisition(cloud_app, monkeypatch):
    owner = "0a9c9000-0000-4000-8000-000000000001"
    client_id = "0a9c9000-0000-4000-8000-000000000002"
    job_id = "0a9c9000-0000-4000-8000-000000000003"

    current = {
        "id": job_id,
        "owner_id": owner,
        "client_id": client_id,
        "title": "AI Engineer",
        "location": "Dubai",
        "status": "Draft",
    }

    updated = {
        **current,
        "title": "Lead AI Engineer",
    }

    mocked = Mock(side_effect=[
        httpx.Response(200, json={"id": owner}),
        httpx.Response(200, json=[{"id": client_id}]),
        httpx.Response(200, json=[current]),
        httpx.Response(200, json=[updated]),
    ])

    monkeypatch.setattr(cloud_app.httpx, "request", mocked)

    with TestClient(cloud_app.app) as client:
        response = client.patch(
            f"/clients/{client_id}/jobs/{job_id}",
            headers={"Authorization": "Bearer test-token"},
            json={"title": "Lead AI Engineer"},
        )

    assert response.status_code == 200
    assert response.json() == updated

    call = mocked.call_args

    assert call.args[0] == "PATCH"
    assert call.args[1].endswith("/rest/v1/talent_roles")

    assert call.kwargs["headers"]["Prefer"] == "return=representation"
    assert call.kwargs["headers"]["Authorization"] == "Bearer test-token"

    assert call.kwargs["params"] == {
        "owner_id": "eq." + owner,
        "client_id": "eq." + client_id,
        "id": "eq." + job_id,
        "status": "eq.Draft",
    }

    assert call.kwargs["json"] == {
        "title": "Lead AI Engineer"
    }


def test_job_list_includes_owner_with_authenticated_owner_filters(cloud_app, monkeypatch):
    owner = "0a9c9000-0000-4000-8000-000000000001"
    other = "0a9c9000-0000-4000-8000-000000000004"
    client_id = "0a9c9000-0000-4000-8000-000000000002"
    job_id = "0a9c9000-0000-4000-8000-000000000003"
    calls = []

    def respond(method, url, **kwargs):
        token = kwargs["headers"]["Authorization"]
        authenticated_owner = other if token == "Bearer other-token" else owner
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id": authenticated_owner})
        calls.append((url, kwargs["params"]))
        assert method == "GET"
        assert kwargs["params"]["owner_id"] == f"eq.{authenticated_owner}"
        if url.endswith("/talent_clients"):
            assert kwargs["params"]["id"] == f"eq.{client_id}"
            return httpx.Response(200, json=[{"id": client_id}] if authenticated_owner == owner else [])
        assert url.endswith("/talent_roles")
        assert kwargs["params"]["client_id"] == f"eq.{client_id}"
        assert "owner_id" in kwargs["params"]["select"].split(",")
        return httpx.Response(200, json=[{"id": job_id, "client_id": client_id, "owner_id": owner}])

    monkeypatch.setattr(cloud_app.httpx, "request", respond)
    with TestClient(cloud_app.app) as client:
        path = f"/clients/{client_id}/jobs"
        response = client.get(path, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        assert response.json() == [{"id": job_id, "client_id": client_id, "owner_id": owner}]
        response = client.get(path, headers={"Authorization": "Bearer other-token"})
        assert response.status_code == 404
        assert len(calls) == 3  # A non-owner never reaches the roles query.
