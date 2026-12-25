"""Local, non-dispatchable evidence inventory for future privacy review.

This deliberately produces no model-ready evidence or competency descriptions.
Free text stays in the caller's local source data and never enters the inventory.
The independent, unconditional provider stop remains in force.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class LocalEvidenceReference(BaseModel):
    """A local assertion; a recruiter attestation is not independent verification."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    source: Literal["cv", "screening", "recruiter_attested", "recruiter_submitted_unverified"]
    competency_slot: int = Field(ge=1, le=10)
    question_id: int | None = Field(default=None, ge=1, le=20)
    source_text: str = Field(min_length=1, max_length=10000, repr=False)
    quote: str = Field(min_length=1, max_length=500, repr=False)
    recruiter_attested: bool = False

    @model_validator(mode="after")
    def check_provenance(self):
        if (self.source == "screening") != (self.question_id is not None):
            raise ValueError("Invalid evidence provenance.")
        if self.source == "recruiter_attested" and not self.recruiter_attested:
            raise ValueError("Recruiter verification is required.")
        if self.source != "recruiter_attested" and self.recruiter_attested:
            raise ValueError("Invalid evidence provenance.")
        if not self.quote.strip() or self.quote not in self.source_text:
            raise ValueError("Evidence does not match its source.")
        return self


class InventoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    evidence_id: str = Field(pattern=r"^E[0-9]{3}$")
    source: Literal["cv", "screening", "recruiter_attested", "recruiter_submitted_unverified"]
    competency_slot: int = Field(ge=1, le=10)


class EvidenceInventory(BaseModel):
    """Only bounded metadata, explicitly not usable as a model request."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    purpose: Literal["local_inventory_not_model_input"] = "local_inventory_not_model_input"
    evidence: tuple[InventoryEntry, ...] = Field(min_length=1, max_length=100)


def build_local_evidence_inventory(records, *, fictional_unverified=False):
    """Return an inventory and local citations; never send either to a provider.

    Citation mapping remains local because exact excerpts may contain personal
    data. References establish exact source matching, not truth or job relevance.
    """
    if (type(fictional_unverified) is not bool or type(records) not in (list, tuple) or not 1 <= len(records) <= 100
            or any(type(record) is not dict for record in records)):
        raise ValueError("Invalid evidence collection.")
    try:
        validated = [LocalEvidenceReference.model_validate(record) for record in records]
    except ValidationError:
        # Do not expose source content through validation errors or logs.
        raise ValueError("Invalid evidence collection.") from None
    if not fictional_unverified and any(record.source == "recruiter_submitted_unverified" for record in validated):
        raise ValueError("Unverified evidence is limited to fictional local fixtures.")
    seen = set()
    entries = []
    citations = {}
    for index, record in enumerate(validated, 1):
        identity = (record.source, record.question_id, record.competency_slot, record.quote)
        if identity in seen:
            raise ValueError("Duplicate evidence reference.")
        seen.add(identity)
        key = f"E{index:03d}"
        entries.append(InventoryEntry(evidence_id=key, source=record.source, competency_slot=record.competency_slot))
        citations[key] = {"source": record.source, "question_id": record.question_id, "quote": record.quote}
    return EvidenceInventory(evidence=tuple(entries)), citations
