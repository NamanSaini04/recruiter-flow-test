"""Invitation acceptance and return login for the isolated staging project."""
import os

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from main import BASE, KEY, ORIGIN, enforce_auth_action_limit, enforce_login_rate_limit


class InvitationProof(BaseModel):
    token_hash: SecretStr = Field(min_length=24, max_length=256)


class PasswordSetup(BaseModel):
    password: SecretStr = Field(min_length=15, max_length=128)


class ReturningTester(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)


def invited(email):
    allowed = os.getenv("STAGING_INVITED_EMAILS", "").lower().split(",")
    return bool(email) and email.strip().lower() in {item.strip() for item in allowed}


async def auth(method, path, *, token=None, payload=None):
    headers = {"apikey": KEY}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.request(method, BASE + "/auth/v1/" + path, headers=headers, json=payload)
    except httpx.RequestError:
        raise HTTPException(503, "The account service is unavailable. Please try again.")
    if response.status_code == 429:
        raise HTTPException(429, "Too many attempts. Please try again later.")
    if response.status_code >= 500:
        raise HTTPException(503, "The account service is unavailable. Please try again.")
    return response


def only_invited(user):
    if not invited(user.get("email")) or not user.get("email_confirmed_at"):
        raise HTTPException(403, "This account does not have a staging invitation.")


def routes(set_gate_cookie):
    router = APIRouter()

    @router.post("/invitation/accept", include_in_schema=False)
    async def accept_invite(data: InvitationProof, request: Request):
        enforce_auth_action_limit(request, "invitation_accept")
        result = await auth("POST", "verify", payload={"type": "invite", "token_hash": data.token_hash.get_secret_value()})
        if not result.is_success:
            raise HTTPException(410, "This invitation has expired or has already been used. If you set a password, sign in below.")
        session = result.json()
        only_invited(session["user"])
        return {"setup_token": session["access_token"], "email": session["user"]["email"]}

    @router.post("/invitation/password", include_in_schema=False)
    async def set_password(data: PasswordSetup, request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 12000:
            raise HTTPException(401, "Open your invitation to set a password.")
        enforce_auth_action_limit(request, "invitation_password")
        user = await auth("GET", "user", token=token)
        if not user.is_success:
            raise HTTPException(401, "Your setup session expired. Ask for a new invitation.")
        only_invited(user.json())
        password = data.password.get_secret_value()
        changed = await auth("PUT", "user", token=token, payload={"password": password})
        if not changed.is_success:
            raise HTTPException(422, "Choose a different password and try again.")
        response = JSONResponse({"email": user.json()["email"]})
        set_gate_cookie(response)
        return response

    @router.post("/invitation/login", include_in_schema=False)
    async def return_login(data: ReturningTester, request: Request):
        email = data.email.strip().lower()
        enforce_login_rate_limit(request, email)
        if not invited(email):
            raise HTTPException(401, "Check your invited email and password.")
        result = await auth("POST", "token?grant_type=password",
                            payload={"email": email, "password": data.password.get_secret_value()})
        if not result.is_success:
            raise HTTPException(401, "Check your invited email and password.")
        session = result.json()
        only_invited(session["user"])
        response = JSONResponse({"access_token": session["access_token"]})
        set_gate_cookie(response)
        return response

    return router
