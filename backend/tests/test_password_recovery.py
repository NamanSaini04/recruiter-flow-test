"""Recovery contract with mocked Supabase; no live accounts or email."""
from unittest.mock import Mock
import httpx
import pytest
from fastapi.testclient import TestClient

EMAIL = "fictional@example.com"
PROOF = "synthetic-recovery-proof-" + "x" * 40
PASSWORD = "fictional-password-12345"


def client(app):
    return TestClient(app, base_url="https://staging.example.test")


@pytest.mark.parametrize("status", [200, 400, 422, 429, 500])
def test_recovery_request_does_not_disclose_provider_outcome(cloud_app, monkeypatch, status):
    send = Mock(return_value=httpx.Response(status, json={"message": "sensitive"}))
    monkeypatch.setattr(cloud_app.httpx, "post", send)
    response = client(cloud_app.app).post("/password-recovery/request", json={"email": EMAIL})
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert response.headers["cache-control"] == "no-store"
    assert send.call_args.kwargs["params"] == {"redirect_to": "https://staging.example.test/reset-password"}
    assert send.call_args.kwargs["json"] == {"email": EMAIL}


def test_request_transport_error_is_indistinguishable(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "post", Mock(side_effect=httpx.ConnectError("synthetic")))
    result = client(cloud_app.app).post("/password-recovery/request", json={"email": EMAIL})
    assert result.status_code == 202 and result.json() == {"status": "accepted"}


def test_reset_verifies_one_time_proof_changes_password_and_revokes(cloud_app, monkeypatch, caplog):
    post = Mock(side_effect=[httpx.Response(200, json={"access_token": "synthetic-access-token"}), httpx.Response(204)])
    put = Mock(return_value=httpx.Response(200, json={}))
    monkeypatch.setattr(cloud_app.httpx, "post", post)
    monkeypatch.setattr(cloud_app.httpx, "put", put)
    with caplog.at_level("INFO"):
        result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD})
    assert result.status_code == 200
    assert result.json() == {"status": "updated", "sessions_revoked": True}
    assert post.call_args_list[0].kwargs["json"] == {"type": "recovery", "token_hash": PROOF}
    assert post.call_args_list[1].kwargs["params"] == {"scope": "global"}
    assert put.call_args.kwargs["headers"]["Authorization"] == "Bearer synthetic-access-token"
    assert put.call_args.kwargs["json"] == {"password": PASSWORD}
    for secret in (PROOF, PASSWORD, "synthetic-access-token"):
        assert secret not in result.text and secret not in caplog.text


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 422])
def test_invalid_expired_or_reused_proof_never_changes_password(cloud_app, monkeypatch, status):
    monkeypatch.setattr(cloud_app.httpx, "post", Mock(return_value=httpx.Response(status)))
    put = Mock()
    monkeypatch.setattr(cloud_app.httpx, "put", put)
    result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD})
    assert result.status_code == 410
    put.assert_not_called()


def test_revocation_failure_does_not_hide_successful_password_change(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "post", Mock(side_effect=[httpx.Response(200, json={"access_token": "synthetic-access-token"}), httpx.ConnectError("offline")]))
    monkeypatch.setattr(cloud_app.httpx, "put", Mock(return_value=httpx.Response(200)))
    result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD})
    assert result.json() == {"status": "updated", "sessions_revoked": False}


def test_bad_verify_payload_cannot_change_password(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "post", Mock(return_value=httpx.Response(200, json={})))
    put = Mock()
    monkeypatch.setattr(cloud_app.httpx, "put", put)
    result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD})
    assert result.status_code == 502
    put.assert_not_called()


def test_failed_password_update_is_not_reported_as_success(cloud_app, monkeypatch):
    post = Mock(return_value=httpx.Response(200, json={"access_token": "synthetic-access-token"}))
    monkeypatch.setattr(cloud_app.httpx, "post", post)
    monkeypatch.setattr(cloud_app.httpx, "put", Mock(return_value=httpx.Response(422)))
    result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD})
    assert result.status_code == 422
    assert post.call_count == 1


def test_short_password_does_not_consume_link(cloud_app, monkeypatch):
    post = Mock()
    monkeypatch.setattr(cloud_app.httpx, "post", post)
    result = client(cloud_app.app).post("/password-recovery/reset", json={"token_hash": PROOF, "password": "abc"})
    assert result.status_code == 422
    assert PROOF not in result.text and "abc" not in result.text
    post.assert_not_called()


def test_recovery_endpoints_have_separate_rate_limits(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app.httpx, "post", Mock(return_value=httpx.Response(400)))
    c = client(cloud_app.app)
    for _ in range(5):
        assert c.post("/password-recovery/request", json={"email": EMAIL}).status_code == 202
        assert c.post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD}).status_code == 410
    assert c.post("/password-recovery/request", json={"email": EMAIL}).status_code == 429
    assert c.post("/password-recovery/reset", json={"token_hash": PROOF, "password": PASSWORD}).status_code == 429


def test_staging_public_pages_and_same_origin_post(staging_app, monkeypatch):
    monkeypatch.setattr(staging_app.main.httpx, "post", Mock(return_value=httpx.Response(200)))
    c = staging_app.client
    assert c.get("/forgot-password").status_code == 200
    assert c.get("/reset-password").status_code == 200
    assert c.post("/password-recovery/request", json={"email": EMAIL}, headers={"Origin": "https://other.example.test"}).status_code == 403
    assert c.post("/password-recovery/request", json={"email": EMAIL}, headers={"Origin": staging_app.staging.ORIGIN}).status_code == 202


def test_staging_reset_requires_same_origin_and_a_verified_recovery_proof(staging_app, monkeypatch):
    verify = Mock(return_value=httpx.Response(400))
    put = Mock()
    monkeypatch.setattr(staging_app.main.httpx, "post", verify)
    monkeypatch.setattr(staging_app.main.httpx, "put", put)
    body = {"token_hash": PROOF, "password": PASSWORD}
    c = staging_app.client
    assert c.post("/password-recovery/reset", json=body, headers={"Origin": "https://other.example.test"}).status_code == 403
    verify.assert_not_called()
    result = c.post("/password-recovery/reset", json=body, headers={"Origin": staging_app.staging.ORIGIN})
    assert result.status_code == 410
    assert PROOF not in result.text and PASSWORD not in result.text
    put.assert_not_called()
