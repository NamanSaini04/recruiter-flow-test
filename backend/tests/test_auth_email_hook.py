"""Offline Auth hook and link exchange contracts; no email or network access."""
import datetime
import json
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient
from standardwebhooks import Webhook


SECRET = "whsec_" + "a" * 44
PROOF = "a" * 64
EMAIL = "fictional-recruiter@example.test"


def signed(event, *, secret=SECRET, old=False):
    body = json.dumps(event, separators=(",", ":")).encode()
    timestamp = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=10 if old else 0)
    signature = Webhook(secret).sign("fictional-event", timestamp, body)
    return body, {"webhook-id": "fictional-event", "webhook-timestamp": str(int(timestamp.timestamp())),
                  "webhook-signature": signature, "content-type": "application/json"}


def event(action, **data):
    return {"user": {"email": EMAIL, "new_email": "fictional-new@example.test"},
            "email_data": {"email_action_type": action, "token_hash": PROOF, **data}}


def test_signed_hook_generates_fixed_origin_links_without_delivery(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", "v1," + SECRET)
    outbox = []
    monkeypatch.setattr(cloud_app.auth_email, "deliver", outbox.append)
    with TestClient(cloud_app.app) as app:
        for action, path in (("signup", "/auth/callback"), ("invite", "/auth/callback"),
                             ("magiclink", "/auth/callback"), ("recovery", "/reset-password")):
            body, headers = signed(event(action, redirect_to="https://evil.example.test/steal"))
            result = app.post("/auth/send-email", content=body, headers=headers)
            assert result.status_code == 200
            sent = outbox.pop()
            assert sent["to"] == EMAIL and PROOF in sent["text"]
            link = sent["text"].splitlines()[2]
            parsed = urlsplit(link)
            assert (parsed.scheme, parsed.netloc, parsed.path) == ("https", "staging.example.test", path)
            assert not parsed.query and parse_qs(parsed.fragment) == {"type": [action], "token_hash": [PROOF]}


def test_hook_rejects_unsigned_stale_bad_action_and_provider_failure(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    outbox = []
    monkeypatch.setattr(cloud_app.auth_email, "deliver", outbox.append)
    with TestClient(cloud_app.app) as app:
        body, headers = signed(event("signup"))
        assert app.post("/auth/send-email", content=body).status_code == 503
        assert app.post("/auth/send-email", content=body + b" ", headers=headers).status_code == 503
        assert app.post("/auth/send-email", content=b"x" * 16385, headers=headers).status_code == 413
        stale, stale_headers = signed(event("signup"), old=True)
        assert app.post("/auth/send-email", content=stale, headers=stale_headers).status_code == 503
        bad, bad_headers = signed(event("unhandled"))
        assert app.post("/auth/send-email", content=bad, headers=bad_headers).status_code == 503
        assert outbox == []
        monkeypatch.setattr(cloud_app.auth_email, "deliver", lambda _: (_ for _ in ()).throw(cloud_app.auth_email.EmailHookError()))
        assert app.post("/auth/send-email", content=body, headers=headers).status_code == 503


def test_email_change_routes_each_proof_to_its_owner(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    outbox = []
    monkeypatch.setattr(cloud_app.auth_email, "deliver", outbox.append)
    body, headers = signed(event("email_change", token_hash_new="b" * 64))
    with TestClient(cloud_app.app) as app:
        assert app.post("/auth/send-email", content=body, headers=headers).status_code == 200
    assert len(outbox) == 2
    assert outbox[0]["to"] == EMAIL and "b" * 64 in outbox[0]["text"]
    assert outbox[1]["to"] == "fictional-new@example.test" and PROOF in outbox[1]["text"]


def test_other_documented_code_actions_are_delivered_only_as_codes(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    outbox = []
    monkeypatch.setattr(cloud_app.auth_email, "deliver", outbox.append)
    with TestClient(cloud_app.app) as app:
        for action in ("email", "reauthentication"):
            body, headers = signed(event(action, token="123456"))
            assert app.post("/auth/send-email", content=body, headers=headers).status_code == 200
    assert len(outbox) == 2
    assert all("123456" in sent["text"] and "token_hash" not in sent["text"] for sent in outbox)


def test_signup_and_invite_link_use_supabase_identity(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    monkeypatch.setenv("AUTH_EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "fictional-provider-key")
    monkeypatch.setenv("AUTH_EMAIL_FROM", "fictional-sender@example.test")
    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/auth/v1/signup"):
            return httpx.Response(200, json={})
        if url.endswith("/auth/v1/verify"):
            return httpx.Response(200, json={"access_token": "fictional-supabase-jwt"})
        raise AssertionError("Unexpected upstream")
    def request(method, url, **kwargs):
        assert method == "GET" and url.endswith("/auth/v1/user")
        assert kwargs["headers"]["Authorization"] == "Bearer fictional-supabase-jwt"
        return httpx.Response(200, json={"id": "00000000-0000-4000-8000-000000000001"})
    def put(url, **kwargs):
        assert url.endswith("/auth/v1/user") and kwargs["headers"]["Authorization"] == "Bearer fictional-supabase-jwt"
        assert kwargs["json"] == {"password": "fictional-long-password"}
        return httpx.Response(200, json={})
    monkeypatch.setattr(cloud_app.httpx, "post", post)
    monkeypatch.setattr(cloud_app.httpx, "request", request)
    monkeypatch.setattr(cloud_app.httpx, "put", put)
    with TestClient(cloud_app.app) as app:
        signup = app.post("/signup", json={"email": EMAIL, "password": "fictional-long-password"})
        assert signup.status_code == 202 and calls[-1][1]["params"] == {"redirect_to": "https://staging.example.test/auth/callback"}
        for action in ("signup", "invite"):
            verified = app.post("/auth/verify-link", json={"type": action, "token_hash": PROOF})
            assert verified.status_code == 200 and verified.json() == {"access_token": "fictional-supabase-jwt"}
            assert calls[-1][1]["json"] == {"type": action, "token_hash": PROOF}
        changed = app.post("/auth/invite-password", headers={"Authorization": "Bearer fictional-supabase-jwt"},
                           json={"password": "fictional-long-password"})
        assert changed.status_code == 200
        assert app.post("/auth/invite-password", json={"password": "fictional-long-password"}).status_code == 401
        assert app.post("/auth/verify-link", json={"type": "recovery", "token_hash": PROOF}).status_code == 422


def test_resend_disabled_by_default_and_no_secret_in_error(cloud_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    monkeypatch.delenv("AUTH_EMAIL_PROVIDER", raising=False)
    body, headers = signed(event("signup"))
    with TestClient(cloud_app.app) as app:
        result = app.post("/auth/send-email", content=body, headers=headers)
    assert result.status_code == 503
    assert PROOF not in result.text and SECRET not in result.text


def test_resend_request_is_opt_in_and_idempotent_with_mock_transport(cloud_app, monkeypatch):
    monkeypatch.setenv("AUTH_EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "fictional-provider-key")
    monkeypatch.setenv("AUTH_EMAIL_FROM", "fictional-sender@example.test")
    calls = []
    def fake_post(url, **kwargs):
        assert url == "https://api.resend.com/emails"
        assert kwargs["follow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == "Bearer fictional-provider-key"
        calls.append(kwargs)
        return httpx.Response(200, json={"id": "fictional-message"})
    monkeypatch.setattr(cloud_app.auth_email.httpx, "post", fake_post)
    message = cloud_app.auth_email.messages(event("recovery"), "https://staging.example.test")[0]
    cloud_app.auth_email.deliver(message)
    cloud_app.auth_email.deliver(message)
    assert len(calls) == 2
    assert calls[0]["headers"]["Idempotency-Key"] == calls[1]["headers"]["Idempotency-Key"]
    assert PROOF not in calls[0]["headers"]["Idempotency-Key"]


def test_staging_allows_only_signed_hook_without_tester_cookie(staging_app, monkeypatch):
    monkeypatch.setenv("SUPABASE_AUTH_HOOK_SECRET", SECRET)
    outbox = []
    monkeypatch.setattr(staging_app.main.auth_email, "deliver", outbox.append)
    body, headers = signed(event("signup"))
    assert staging_app.client.get("/auth/callback").status_code == 200
    assert staging_app.client.post("/auth/send-email", content=body).status_code == 503
    assert staging_app.client.post("/auth/send-email", content=body, headers=headers).status_code == 200
    assert len(outbox) == 1
    assert staging_app.client.post("/auth/verify-link", json={"type": "signup", "token_hash": PROOF}).status_code == 403
