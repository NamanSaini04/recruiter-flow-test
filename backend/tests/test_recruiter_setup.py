"""Fictional authenticated onboarding; cloud transport is mocked."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient


def body(**values):
    return {"display_name": "Fictional Recruiter", "workspace_name": None,
            "selected_client_id": None, "expected_revision": 0, **values}


def test_local_setup_recovers_across_signout_and_does_not_create_clients(client, auth_headers):
    assert client.get("/recruiter/setup").status_code == 401
    assert client.get("/recruiter/setup", headers=auth_headers).json() == {"setup": None}
    assert client.get("/clients", headers=auth_headers).json() == []
    first = client.put("/recruiter/setup", headers=auth_headers, json=body())
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    saved = first.json()["setup"]
    assert saved["revision"] == 1 and saved["workspace_name"] is None
    assert client.put("/recruiter/setup", headers=auth_headers, json=body()).json()["setup"] == saved
    customer = client.post("/clients", headers=auth_headers, json={"name":"Fictional Client"}).json()
    updated = client.put("/recruiter/setup", headers=auth_headers, json=body(workspace_name="Fictional Workspace", selected_client_id=customer["id"], expected_revision=1))
    assert updated.status_code == 200 and updated.json()["setup"]["revision"] == 2
    assert client.put("/recruiter/setup", headers=auth_headers, json=body(workspace_name="Other", expected_revision=1)).status_code == 409
    assert client.post("/logout", headers=auth_headers).status_code == 200
    assert client.get("/recruiter/setup", headers=auth_headers).status_code == 401
    login = client.post("/session", json={"email":"demo@example.test", "password":"local-test-password"}).json()
    restored = client.get("/recruiter/setup", headers={"Authorization":"Bearer " + login["access_token"]})
    assert restored.json()["setup"] == updated.json()["setup"]
    assert len(client.get("/clients", headers={"Authorization":"Bearer " + login["access_token"]}).json()) == 1


def test_local_foreign_or_deleted_customer_never_restored(client, local_app, auth_headers):
    customer = client.post("/clients", headers=auth_headers, json={"name":"Fictional Client"}).json()
    assert client.put("/recruiter/setup", headers=auth_headers, json=body(selected_client_id=str(uuid4()))).status_code == 404
    response = client.put("/recruiter/setup", headers=auth_headers, json=body(selected_client_id=customer["id"]))
    with local_app.connect() as db:
        db.execute("DELETE FROM talent_clients WHERE id=?", (customer["id"],))
    restored = client.get("/recruiter/setup", headers=auth_headers).json()["setup"]
    assert restored["selected_client_id"] is None and restored["selected_client_unavailable"] is True
    assert restored["revision"] == response.json()["setup"]["revision"]


def test_strict_input_and_bounded_body(client, auth_headers):
    assert client.put("/recruiter/setup", headers=auth_headers, json=body(owner_id=str(uuid4()))).status_code == 422
    assert client.put("/recruiter/setup", headers=auth_headers, json=body(display_name="fake\u202ename")).status_code == 422
    assert client.put("/recruiter/setup", headers=auth_headers, json=body(display_name="x" * 5000)).status_code == 413


def test_prefixed_and_trailing_setup_paths_keep_the_body_limit(local_app):
    with TestClient(local_app.app, root_path="/prefix", raise_server_exceptions=False) as client:
        for path in ("/prefix/recruiter/setup", "/prefix/recruiter/setup/", "/recruiter/setup"):
            response = client.put(path, content=b"x" * 4097, headers={"content-type": "application/json"})
            assert response.status_code == 413


def test_simultaneous_first_save_is_idempotent(local_app):
    user = (local_app.DEMO_ID, "fictional-token")
    request = local_app.SetupInput.model_validate(body())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: local_app._local_setup(user, request), range(2)))
    assert results[0] == results[1] and results[0]["setup"]["revision"] == 1


def test_cloud_actor_is_verified_and_owner_is_never_caller_supplied(cloud_app, monkeypatch):
    owner = str(uuid4()); setup_id = str(uuid4()); token = "fictional-token"
    def reply(method, url, **kwargs):
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id":owner})
        assert url.endswith("/rest/v1/rpc/put_recruiter_setup")
        assert kwargs["headers"]["Authorization"] == "Bearer " + token
        assert kwargs["json"] == {"p_display_name":"Fictional Recruiter", "p_workspace_name":None, "p_selected_client_id":None, "p_expected_revision":0}
        return httpx.Response(200, json={"setup":{"id":setup_id,"owner_id":owner,"display_name":"Fictional Recruiter", "workspace_name":None,"selected_client_id":None,"selected_client_unavailable":False,"revision":1}})
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(side_effect=reply))
    with TestClient(cloud_app.app) as client:
        response = client.put("/recruiter/setup", headers={"Authorization":"Bearer " + token}, json=body())
    assert response.status_code == 200 and response.json()["setup"]["owner_id"] == owner


def test_cloud_wrong_owner_and_forged_selected_client_fail_closed(cloud_app, monkeypatch):
    owner, other, setup_id, client_id = map(str, (uuid4(),uuid4(),uuid4(),uuid4()))
    def reply(method, url, **kwargs):
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id":owner})
        if url.endswith("/rest/v1/rpc/get_recruiter_setup"):
            return httpx.Response(200, json={"setup":{"id":setup_id,"owner_id":other,"display_name":"Fictional", "workspace_name":None,"selected_client_id":None,"selected_client_unavailable":False,"revision":1}})
        raise AssertionError("Unexpected request")
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(side_effect=reply))
    with TestClient(cloud_app.app) as client:
        assert client.get("/recruiter/setup", headers={"Authorization":"Bearer fake"}).status_code == 502
    def forged(method, url, **kwargs):
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id":owner})
        if url.endswith("/rest/v1/rpc/get_recruiter_setup"):
            return httpx.Response(200, json={"setup":{"id":setup_id,"owner_id":owner,"display_name":"Fictional", "workspace_name":None,"selected_client_id":client_id,"selected_client_unavailable":False,"revision":1}})
        if url.endswith("/rest/v1/talent_clients"):
            return httpx.Response(200, json=[])
        raise AssertionError("Unexpected request")
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(side_effect=forged))
    with TestClient(cloud_app.app) as client:
        assert client.get("/recruiter/setup", headers={"Authorization":"Bearer fake"}).status_code == 502


def test_cloud_denial_does_not_provision_or_disclose_access(cloud_app, monkeypatch):
    owner = str(uuid4())
    calls = []
    def reply(method, url, **kwargs):
        calls.append(url)
        if url.endswith("/auth/v1/user"):
            return httpx.Response(200, json={"id": owner})
        assert url.endswith("/rest/v1/rpc/get_recruiter_setup")
        return httpx.Response(403, json={"message": "fictional private details"})
    monkeypatch.setattr(cloud_app.httpx, "request", Mock(side_effect=reply))
    with TestClient(cloud_app.app) as client:
        response = client.get("/recruiter/setup", headers={"Authorization": "Bearer fictional-token"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Recruiter setup is unavailable."}
    assert len(calls) == 2 and not any("grant" in url for url in calls)
