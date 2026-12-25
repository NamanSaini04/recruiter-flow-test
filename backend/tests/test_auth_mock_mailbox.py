"""Fictional, in-memory Auth/mailbox contract; never used for delivery.

This exercises the application's existing request/reset endpoints with a
stateful fake upstream. It is not a Supabase Send Email Hook and does not
establish real provider, browser-link or Auth behavior.
"""
import json
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi.testclient import TestClient

ADDRESS = "fictional-recruiter@example.com"
OTHER_ADDRESS = "fictional-unknown@example.com"
NEW_PASSWORD = "fictional-new-password-only"


class FictionalAuthMailbox:
    """Minimal, deliberately non-networked model for one synthetic account."""

    def __init__(self):
        self._proof = None
        self._session = None
        self._password_changed = False
        self._revoked = False
        self.outbox = []

    def __call__(self, request):
        assert request.url.scheme == "https" and request.url.host == "supabase.example.test"
        assert request.headers.get("apikey") == "fake-test-key"
        path, body = request.url.path, json.loads(request.content or b"{}")
        if path == "/auth/v1/recover" and request.method == "POST":
            assert dict(request.url.params) == {"redirect_to": "https://staging.example.test/reset-password"}
            assert set(body) == {"email"}
            if body["email"] == ADDRESS:
                self._proof = secrets.token_hex(32)
                fragment = urlencode({"token_hash": self._proof, "type": "recovery"})
                self.outbox.append("https://staging.example.test/reset-password#" + fragment)
            return httpx.Response(200, json={})
        if path == "/auth/v1/verify" and request.method == "POST":
            if body.get("type") != "recovery" or not self._proof or body.get("token_hash") != self._proof:
                return httpx.Response(410, json={})
            self._proof = None
            self._session = secrets.token_hex(32)
            return httpx.Response(200, json={"access_token": self._session})
        if path == "/auth/v1/user" and request.method == "PUT":
            if not self._session or request.headers.get("authorization") != "Bearer " + self._session:
                raise AssertionError("Fictional Auth session was not forwarded correctly")
            if body.get("password") != NEW_PASSWORD:
                raise AssertionError("Fictional password update was not forwarded correctly")
            self._password_changed = True
            return httpx.Response(200, json={})
        if path == "/auth/v1/logout" and request.method == "POST":
            if not self._session or request.headers.get("authorization") != "Bearer " + self._session:
                raise AssertionError("Fictional Auth session was not forwarded correctly")
            assert dict(request.url.params) == {"scope": "global"}
            self._session = None
            self._revoked = True
            return httpx.Response(204)
        raise AssertionError("Unexpected fictional Auth request")


def test_recovery_from_fictional_mailbox_through_app_boundary(cloud_app, monkeypatch, caplog):
    mailbox = FictionalAuthMailbox()
    with httpx.Client(transport=httpx.MockTransport(mailbox), follow_redirects=False) as upstream:
        def post(url, **kwargs):
            assert kwargs.get("follow_redirects") is False
            return upstream.post(url, **kwargs)

        def put(url, **kwargs):
            assert kwargs.get("follow_redirects") is False
            return upstream.put(url, **kwargs)

        monkeypatch.setattr(cloud_app.httpx, "post", post)
        monkeypatch.setattr(cloud_app.httpx, "put", put)
        with TestClient(cloud_app.app) as app:
            requested = app.post("/password-recovery/request", json={"email": ADDRESS})
            unknown = app.post("/password-recovery/request", json={"email": OTHER_ADDRESS})
            assert requested.status_code == unknown.status_code == 202
            assert requested.json() == unknown.json() == {"status": "accepted"}
            assert len(mailbox.outbox) == 1
            parsed = urlsplit(mailbox.outbox.pop())
            assert parsed.scheme == "https" and parsed.netloc == "staging.example.test"
            assert parsed.path == "/reset-password" and not parsed.query
            fragment = parse_qs(parsed.fragment, strict_parsing=True)
            assert set(fragment) == {"token_hash", "type"} and fragment["type"] == ["recovery"]
            proof = fragment["token_hash"][0]
            reset = app.post("/password-recovery/reset", json={"token_hash": proof, "password": NEW_PASSWORD})
            reused = app.post("/password-recovery/reset", json={"token_hash": proof, "password": NEW_PASSWORD})
            assert reset.status_code == 200 and reset.json() == {"status": "updated", "sessions_revoked": True}
            assert reused.status_code == 410
            assert mailbox._password_changed and mailbox._revoked
            for response in (requested, unknown, reset, reused):
                assert "no-store" in response.headers["cache-control"]
                if any(secret in response.text for secret in (ADDRESS, OTHER_ADDRESS, proof, NEW_PASSWORD)):
                    raise AssertionError("An Auth response exposed a fictional input")
            if any(secret in caplog.text for secret in (ADDRESS, OTHER_ADDRESS, proof, NEW_PASSWORD)):
                raise AssertionError("The Auth log exposed a fictional input")
