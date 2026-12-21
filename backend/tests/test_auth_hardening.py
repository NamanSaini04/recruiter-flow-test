"""Regression tests for trusted ownership and unexpected Auth responses.

Uses the existing offline cloud_app fixture. No real credentials, network
requests or database writes are needed.
"""
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

OWNER = "0a9c9000-0000-4000-8000-000000000001"
OTHER_OWNER = "0a9c9000-0000-4000-8000-000000000002"
OTHER_ID = "0a9c9000-0000-4000-8000-000000000003"
TOKEN = "test-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
LOGIN = {"email": "person@example.test", "password": "offline-test-password"}


def invalid_payloads(field):
    return [
        pytest.param({}, id="missing-field"),
        pytest.param([], id="wrong-container"),
        pytest.param({field: None}, id="null-value"),
        pytest.param({field: 123}, id="non-string"),
        pytest.param({field: ""}, id="empty-string"),
        pytest.param({field: "   "}, id="whitespace-only"),
    ]


@pytest.mark.parametrize("payload", invalid_payloads("id"))
def test_bad_identity_stops_before_data_access(cloud_app, monkeypatch, payload):
    request = Mock(return_value=httpx.Response(200, json=payload))
    monkeypatch.setattr(cloud_app.httpx, "request", request)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.get("/clients", headers=HEADERS)
    assert response.status_code == 502
    assert request.call_count == 1
    assert request.call_args.args[0] == "GET"
    assert request.call_args.args[1].endswith("/auth/v1/user")
    assert request.call_args.kwargs["headers"]["Authorization"] == HEADERS["Authorization"]


@pytest.mark.parametrize("payload", invalid_payloads("access_token"))
def test_bad_login_response_is_controlled(cloud_app, monkeypatch, payload):
    request = Mock(return_value=httpx.Response(200, json=payload))
    monkeypatch.setattr(cloud_app.httpx, "request", request)
    with TestClient(cloud_app.app, raise_server_exceptions=False) as client:
        response = client.post("/session", json=LOGIN)
    assert response.status_code == 502
    assert "access_token" not in response.json()
    assert request.call_count == 1
    assert request.call_args.args[0] == "POST"
    assert request.call_args.args[1].endswith("/auth/v1/token?grant_type=password")


def test_rows_cannot_override_verified_owner(cloud_app, monkeypatch):
    upstream = Mock(return_value=[])
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    result = cloud_app.rows(
        "talent_clients", (OWNER, TOKEN),
        {"owner_id": OTHER_OWNER, "id": OTHER_ID}, "id"
    )
    assert result == []
    upstream.assert_called_once()
    assert upstream.call_args.args[:3] == ("GET", "/rest/v1/talent_clients", TOKEN)
    params = upstream.call_args.kwargs["params"]
    assert params["owner_id"] == "eq." + OWNER
    assert params["id"] == "eq." + OTHER_ID
    assert params["select"] == "id"


def test_insert_cannot_override_generated_id_or_verified_owner(cloud_app, monkeypatch):
    upstream = Mock(side_effect=lambda *args, **kwargs: [kwargs["json"]])
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    result = cloud_app.insert(
        "talent_clients", (OWNER, TOKEN),
        {"owner_id": OTHER_OWNER, "id": OTHER_ID, "name": "Offline test"}
    )
    upstream.assert_called_once()
    assert upstream.call_args.args[:3] == ("POST", "/rest/v1/talent_clients", TOKEN)
    record = upstream.call_args.kwargs["json"]
    assert record["owner_id"] == OWNER
    assert UUID(record["id"]).version == 4
    assert record["id"] != OTHER_ID
    assert record["name"] == "Offline test"
    assert result == record


def test_valid_login_response_still_works(cloud_app, monkeypatch):
    upstream = Mock(return_value=httpx.Response(200, json={"access_token": TOKEN}))
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app) as client:
        response = client.post("/session", json=LOGIN)
    assert response.status_code == 200
    assert response.json() == {"access_token": TOKEN}


def test_valid_identity_still_reaches_data_access(cloud_app, monkeypatch):
    upstream = Mock(side_effect=[
        httpx.Response(200, json={"id": OWNER}),
        httpx.Response(200, json=[]),
    ])
    monkeypatch.setattr(cloud_app.httpx, "request", upstream)
    with TestClient(cloud_app.app) as client:
        response = client.get("/clients", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == []
    assert upstream.call_count == 2
    assert upstream.call_args.args[1].endswith("/rest/v1/talent_clients")
    assert upstream.call_args.kwargs["params"]["owner_id"] == "eq." + OWNER
    assert upstream.call_args.kwargs["headers"]["Authorization"] == HEADERS["Authorization"]
