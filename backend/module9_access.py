"""Default-off isolated role-assignment foundation, not a legacy RBAC cutover.

The database rechecks session, administrator membership, AAL2 and each exact
scope. No assignment made here authorizes an existing application endpoint.
"""
import os
import time
from typing import Literal
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


Role = Literal["recruiter", "interviewer", "hiring_manager"]


def _nonzero(value: UUID) -> UUID:
    if not value.int:
        raise ValueError("Invalid identifier.")
    return value


class GrantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    request_id: UUID
    subject_id: UUID
    client_id: UUID
    job_id: UUID
    role_name: Role
    release_version: int | None = Field(default=None, strict=True, ge=1, le=2147483647)
    _ids = field_validator("id", "request_id", "subject_id", "client_id", "job_id")(_nonzero)

    @model_validator(mode="after")
    def exact_scope(self):
        if (self.role_name == "hiring_manager") != (self.release_version is not None):
            raise ValueError("Hiring manager assignments require a released version.")
        return self


class RevokeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: UUID
    job_id: UUID
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=1, le=1)
    _ids = field_validator("client_id", "job_id", "request_id")(_nonzero)


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    subject_id: UUID
    client_id: UUID
    job_id: UUID
    role_name: Role
    release_version: int | None = Field(strict=True, ge=1, le=2147483647)
    state: Literal["active", "scope_unavailable", "revoked"]
    revision: int = Field(strict=True, ge=1, le=2)
    created_by: UUID
    created_at: AwareDatetime
    revoked_by: UUID | None
    revoked_at: AwareDatetime | None
    _ids = field_validator("id", "subject_id", "client_id", "job_id", "created_by")(_nonzero)

    @model_validator(mode="after")
    def consistent(self):
        if (self.role_name == "hiring_manager") != (self.release_version is not None):
            raise ValueError("Invalid release scope.")
        if self.state in ("active", "scope_unavailable"):
            if self.revision != 1 or self.revoked_by is not None or self.revoked_at is not None:
                raise ValueError("Invalid assignment state.")
        elif self.revision != 2 or self.revoked_by is None or not self.revoked_by.int or self.revoked_at is None:
            raise ValueError("Invalid assignment state.")
        return self


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    actor_id: UUID | None
    subject_id: UUID
    action: Literal["grant", "revoke", "scope_detached"]
    grant_id: UUID
    client_id: UUID
    job_id: UUID
    role_name: Role
    release_version: int | None = Field(strict=True, ge=1, le=2147483647)
    created_at: AwareDatetime
    _ids = field_validator("subject_id", "grant_id", "client_id", "job_id")(_nonzero)

    @model_validator(mode="after")
    def exact_scope(self):
        if (self.role_name == "hiring_manager") != (self.release_version is not None):
            raise ValueError("Invalid release scope.")
        if (self.action == "scope_detached") != (self.actor_id is None):
            raise ValueError("Invalid event actor.")
        if self.actor_id is not None:
            _nonzero(self.actor_id)
        return self


def _api_admin_aal2(user):
    """Inspect claims only after identity() verified this same token via Auth.

    The database independently checks signed PostgREST claims, session,
    administrator membership, account state and a verified MFA factor.
    """
    try:
        actor, token = user
        actor = UUID(str(actor))
        if not actor.int or not isinstance(token, str) or not token:
            raise ValueError("Invalid actor.")
        claims = jwt.decode(token, options={"verify_signature": False})
        session = UUID(claims["session_id"])
        expiry = claims["exp"]
        if (not session.int or claims.get("sub") != str(actor) or claims.get("role") != "authenticated"
                or claims.get("aal") != "aal2" or type(expiry) is not int or expiry <= time.time()):
            raise ValueError("Administrator verification required.")
        return actor
    except (ValueError, TypeError, KeyError, AttributeError, jwt.InvalidTokenError):
        raise HTTPException(403, "Administrator verification required.") from None


def _grant(raw, *, client, job, grant=None):
    try:
        value = Grant.model_validate(raw)
        if value.client_id != client or value.job_id != job or (grant is not None and value.id != grant):
            raise ValueError("Invalid assignment scope.")
        return value
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Assignment could not be verified.") from None


def make_access_router(identity, require_isolated, rpc):
    """Create a router using already-authenticated user tokens, never service role.

    `rpc(name, user, payload)` must forward the exact user's token to the
    named PostgREST RPC and map failures without exposing upstream content.
    """
    router = APIRouter(prefix="/module9/access", tags=["isolated role foundation"])

    def gate():
        if os.getenv("MODULE9_ACCESS_DEV_ENABLED") != "true":
            raise HTTPException(503, "Role assignment is unavailable.")
        require_isolated()

    @router.post("/grants")
    def grant(data: GrantInput, response: Response, _ready=Depends(gate), user=Depends(identity)):
        actor = _api_admin_aal2(user)
        raw = rpc("m9_access_grant", user, {"p_id": str(data.id), "p_request_id": str(data.request_id),
             "p_subject_id": str(data.subject_id), "p_client_id": str(data.client_id), "p_job_id": str(data.job_id),
             "p_role_name": data.role_name, "p_release_version": data.release_version})
        value = _grant(raw, client=data.client_id, job=data.job_id, grant=data.id)
        if (value.created_by != actor or value.subject_id != data.subject_id or value.role_name != data.role_name
                or value.release_version != data.release_version):
            raise HTTPException(502, "Assignment could not be verified.")
        response.headers["Cache-Control"] = "no-store"
        return value

    @router.post("/grants/{grant_id}/revoke")
    def revoke(grant_id: UUID, data: RevokeInput, response: Response, _ready=Depends(gate), user=Depends(identity)):
        actor = _api_admin_aal2(user)
        if not grant_id.int:
            raise HTTPException(422, "Invalid assignment.")
        raw = rpc("m9_access_revoke", user, {"p_id": str(grant_id), "p_client_id": str(data.client_id),
              "p_job_id": str(data.job_id), "p_expected_revision": data.expected_revision, "p_request_id": str(data.request_id)})
        value = _grant(raw, client=data.client_id, job=data.job_id, grant=grant_id)
        if value.state != "revoked" or value.revoked_by != actor:
            raise HTTPException(502, "Revocation could not be verified.")
        response.headers["Cache-Control"] = "no-store"
        return value

    @router.get("/grants")
    def grants(client_id: UUID, job_id: UUID, response: Response, offset: int = Query(0, ge=0, le=1000000),
               _ready=Depends(gate), user=Depends(identity)):
        _api_admin_aal2(user)
        if not client_id.int or not job_id.int:
            raise HTTPException(422, "Invalid assignment scope.")
        raw = rpc("m9_access_list", user, {"p_client_id": str(client_id), "p_job_id": str(job_id), "p_offset": offset})
        if (not isinstance(raw, dict) or set(raw) != {"items", "has_more"} or not isinstance(raw["items"], list)
                or len(raw["items"]) > 50 or type(raw["has_more"]) is not bool):
            raise HTTPException(502, "Assignment list could not be verified.")
        items = [_grant(item, client=client_id, job=job_id) for item in raw["items"]]
        if len({item.id for item in items}) != len(items):
            raise HTTPException(502, "Assignment list could not be verified.")
        response.headers["Cache-Control"] = "no-store"
        return {"items": items, "has_more": raw["has_more"], "legacy_routes_enforced": False}

    @router.get("/history")
    def history(client_id: UUID, job_id: UUID, response: Response, offset: int = Query(0, ge=0, le=1000000),
                _ready=Depends(gate), user=Depends(identity)):
        _api_admin_aal2(user)
        if not client_id.int or not job_id.int:
            raise HTTPException(422, "Invalid history scope.")
        raw = rpc("m9_access_history", user, {"p_client_id": str(client_id), "p_job_id": str(job_id), "p_offset": offset})
        if (not isinstance(raw, dict) or set(raw) != {"events", "has_more"} or not isinstance(raw["events"], list)
                or len(raw["events"]) > 50 or type(raw["has_more"]) is not bool):
            raise HTTPException(502, "Access history could not be verified.")
        try:
            events = [Event.model_validate(item) for item in raw["events"]]
            if any(item.client_id != client_id or item.job_id != job_id for item in events) or len({item.id for item in events}) != len(events):
                raise ValueError("Invalid history scope.")
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, "Access history could not be verified.") from None
        response.headers["Cache-Control"] = "no-store"
        return {"events": events, "has_more": raw["has_more"], "legacy_routes_enforced": False}

    return router
