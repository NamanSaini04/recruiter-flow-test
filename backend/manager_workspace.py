"""Strict models for the isolated, identity-bound manager workspace prototype."""
from typing import Literal
from uuid import UUID
import unicodedata

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


def safe_text(value: str) -> str:
    if any(unicodedata.category(ch) in ('Cc', 'Cf') and ch not in '\n\t' for ch in value):
        raise ValueError('Unsupported control characters.')
    return value


class InviteInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    invite_id: UUID
    manager_id: UUID
    version: int = Field(strict=True, ge=1, le=2147483647)

    @field_validator('invite_id', 'manager_id')
    @classmethod
    def nonzero_id(cls, value):
        if not value.int:
            raise ValueError('Invalid identifier.')
        return value


class RedeemInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(strict=True, min_length=80, max_length=80)


class RevokeInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(strict=True, ge=1, le=2147483646)
    request_id: UUID

    @field_validator('request_id')
    @classmethod
    def nonzero_request(cls, value):
        if not value.int:
            raise ValueError('Invalid request.')
        return value


class OffboardingRecord(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    state: Literal['pending', 'active', 'revoked']
    revision: int = Field(strict=True, ge=1, le=2147483647)

    @field_validator('id')
    @classmethod
    def nonzero_id(cls, value):
        if not value.int:
            raise ValueError('Invalid identifier.')
        return value


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)
    candidate_kind: Literal['apply', 'hunt']
    candidate_id: UUID
    strengths: str = Field(strict=True, max_length=2000)
    concerns: str = Field(strict=True, max_length=2000)
    questions: str = Field(strict=True, max_length=2000)

    _texts = field_validator('strengths', 'concerns', 'questions')(safe_text)

    @field_validator('request_id', 'candidate_id')
    @classmethod
    def nonzero_id(cls, value):
        if not value.int:
            raise ValueError('Invalid identifier.')
        return value

    @model_validator(mode='after')
    def require_content(self):
        if not any(value.strip() for value in (self.strengths, self.concerns, self.questions)):
            raise ValueError('At least one feedback field is required.')
        return self


class Access(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    client_id: UUID
    job_id: UUID
    owner_id: UUID
    manager_id: UUID
    version: int = Field(strict=True, ge=1, le=2147483647)
    state: Literal['pending', 'active', 'revoked']
    revision: int = Field(strict=True, ge=1, le=2147483647)
    created_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode='after')
    def valid_times(self):
        if (any(not value.int for value in (self.id, self.client_id, self.job_id, self.owner_id, self.manager_id))
                or self.expires_at <= self.created_at or self.owner_id == self.manager_id):
            raise ValueError('Invalid invitation.')
        return self


class Feedback(BaseModel):
    model_config = ConfigDict(extra='forbid')
    invitation_id: UUID
    candidate_kind: Literal['apply', 'hunt']
    candidate_id: UUID
    revision: int = Field(strict=True, ge=1, le=2147483647)
    request_id: UUID
    strengths: str = Field(strict=True, max_length=2000)
    concerns: str = Field(strict=True, max_length=2000)
    questions: str = Field(strict=True, max_length=2000)
    actor_id: UUID
    created_at: AwareDatetime

    _texts = field_validator('strengths', 'concerns', 'questions')(safe_text)

    @model_validator(mode='after')
    def require_content(self):
        if (any(not value.int for value in (self.invitation_id, self.candidate_id, self.request_id, self.actor_id))
                or not any(value.strip() for value in (self.strengths, self.concerns, self.questions))):
            raise ValueError('At least one feedback field is required.')
        return self


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    invitation_id: UUID
    action: Literal['invited', 'accepted', 'revoked', 'feedback']
    actor_id: UUID
    candidate_kind: Literal['apply', 'hunt'] | None
    candidate_id: UUID | None
    revision: int | None = Field(ge=1, le=2147483647, strict=True)
    created_at: AwareDatetime

    @model_validator(mode='after')
    def valid_candidate(self):
        if self.action == 'feedback':
            if self.candidate_kind is None or self.candidate_id is None or self.revision is None:
                raise ValueError('Invalid feedback event.')
        elif self.candidate_kind is not None or self.candidate_id is not None:
            raise ValueError('Invalid access event.')
        return self
