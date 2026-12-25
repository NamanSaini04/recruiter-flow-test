"""Validated, actor-owned recruiter setup. No authentication secrets are stored."""
import unicodedata
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def clean_name(value, maximum, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid setup name.")
    value = value.strip()
    if optional and not value:
        return None
    if not 1 <= len(value) <= maximum or any(unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
        raise ValueError("Invalid setup name.")
    return value


class SetupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str
    workspace_name: str | None
    selected_client_id: UUID | None
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)

    @field_validator("display_name")
    @classmethod
    def display(cls, value):
        return clean_name(value, 120)

    @field_validator("workspace_name")
    @classmethod
    def workspace(cls, value):
        return clean_name(value, 160, optional=True)


class SetupRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    owner_id: UUID
    display_name: str
    workspace_name: str | None
    selected_client_id: UUID | None
    selected_client_unavailable: bool = Field(strict=True)
    revision: int = Field(strict=True, ge=1, le=2147483647)

    @model_validator(mode="after")
    def valid_selection(self):
        if self.selected_client_unavailable and self.selected_client_id is not None:
            raise ValueError("Invalid setup selection.")
        return self

    @field_validator("display_name")
    @classmethod
    def display(cls, value):
        if clean_name(value, 120) != value:
            raise ValueError("Invalid setup name.")
        return value

    @field_validator("workspace_name")
    @classmethod
    def workspace(cls, value):
        if clean_name(value, 160, optional=True) != value:
            raise ValueError("Invalid setup name.")
        return value
