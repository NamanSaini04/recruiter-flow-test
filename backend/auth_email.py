"""Signed Supabase Auth Send Email Hook. Auth remains the identity authority."""
import hashlib
import html
import os
import re
from urllib.parse import urlencode

import httpx
from email_validator import EmailNotValidError, validate_email
from standardwebhooks import Webhook, WebhookVerificationError


PROOF = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
OTP = re.compile(r"^[A-Za-z0-9]{4,12}$")
ADDRESS = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
LINK_ACTIONS = {
    "signup": ("Confirm your recruiter email", "/auth/callback"),
    "invite": ("Accept your recruiter invitation", "/auth/callback"),
    "magiclink": ("Sign in to your recruiter workspace", "/auth/callback"),
    "recovery": ("Reset your recruiter password", "/reset-password"),
}


class EmailHookError(Exception):
    pass


def callback_enabled():
    return (os.getenv("AUTH_EMAIL_PROVIDER") == "resend" and
            bool(os.getenv("SUPABASE_AUTH_HOOK_SECRET")) and
            bool(os.getenv("RESEND_API_KEY")) and
            bool(os.getenv("AUTH_EMAIL_FROM")))


def verify_event(body: bytes, headers: dict):
    secret = os.getenv("SUPABASE_AUTH_HOOK_SECRET", "")
    if not secret or len(body) > 16384:
        raise EmailHookError("Hook unavailable or invalid.")
    if secret.startswith("v1,"):
        secret = secret[3:]
    try:
        event = Webhook(secret).verify(body, headers)
    except (WebhookVerificationError, ValueError, TypeError):
        raise EmailHookError("Hook signature invalid.") from None
    if not isinstance(event, dict) or not isinstance(event.get("user"), dict) or not isinstance(event.get("email_data"), dict):
        raise EmailHookError("Hook payload invalid.")
    return event


def _address(value):
    if not isinstance(value, str) or len(value) > 320 or not ADDRESS.fullmatch(value):
        raise EmailHookError("Hook recipient invalid.")
    try:
        # Accept reserved fictional domains in isolated tests; provider domain
        # and sender authorization remain separate deployment configuration.
        validate_email(value, check_deliverability=False, test_environment=True)
    except EmailNotValidError:
        raise EmailHookError("Hook recipient invalid.") from None
    return value


def _proof(value):
    if not isinstance(value, str) or not PROOF.fullmatch(value):
        raise EmailHookError("Hook proof invalid.")
    return value


def _message(address, subject, text, link=None):
    if link:
        text += "\n\n" + link + "\n\nIf you did not request this, ignore this message."
        content = f"<p>{html.escape(subject)}</p><p><a href=\"{html.escape(link, quote=True)}\">Continue securely</a></p>"
    else:
        content = f"<p>{html.escape(text)}</p>"
    return {"to": address, "subject": subject, "text": text, "html": content}


def messages(event, origin):
    user, data = event["user"], event["email_data"]
    action = data.get("email_action_type")
    if action in LINK_ACTIONS:
        subject, path = LINK_ACTIONS[action]
        recipient = _address(user.get("email"))
        proof = _proof(data.get("token_hash"))
        link = origin + path + "#" + urlencode({"type": action, "token_hash": proof})
        return [_message(recipient, subject, "Use this one-time link to continue.", link)]
    if action == "email_change":
        new = _address(user.get("new_email"))
        result = []
        # Supabase names these hashes in reverse: token_hash_new is for the old address.
        if data.get("token_hash_new"):
            old = _address(user.get("email"))
            old_link = origin + "/auth/callback#" + urlencode({"type": "email_change", "token_hash": _proof(data["token_hash_new"])})
            result.append(_message(old, "Confirm your email change", "Confirm this email change.", old_link))
        new_link = origin + "/auth/callback#" + urlencode({"type": "email_change", "token_hash": _proof(data.get("token_hash"))})
        result.append(_message(new, "Confirm your new email", "Confirm this new email address.", new_link))
        return result
    if action in {"email", "reauthentication"}:
        recipient = _address(user.get("email"))
        code = data.get("token")
        if not isinstance(code, str) or not OTP.fullmatch(code):
            raise EmailHookError("Hook code invalid.")
        return [_message(recipient, "Your verification code", "Your one-time verification code is " + code + ".")]
    raise EmailHookError("Unsupported Auth email action.")


def deliver(message):
    # Deliberately disabled until explicitly configured with a verified sender.
    if os.getenv("AUTH_EMAIL_PROVIDER") != "resend":
        raise EmailHookError("Email provider unavailable.")
    key = os.getenv("RESEND_API_KEY", "")
    sender = os.getenv("AUTH_EMAIL_FROM", "")
    if not key:
        raise EmailHookError("Email provider unavailable.")
    sender = _address(sender)
    digest = hashlib.sha256((message["to"] + "\0" + message["subject"] + "\0" + message["text"]).encode()).hexdigest()
    try:
        result = httpx.post("https://api.resend.com/emails", headers={
            "Authorization": "Bearer " + key,
            "Idempotency-Key": digest,
        }, json={"from": sender, **message}, timeout=10, follow_redirects=False)
    except httpx.RequestError:
        raise EmailHookError("Email provider unavailable.") from None
    if result.status_code != 200 and result.status_code != 201:
        raise EmailHookError("Email provider rejected delivery.")
