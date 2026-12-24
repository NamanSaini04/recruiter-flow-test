"""Offline validation primitives for a future attested shortlist capture.

These functions are deliberately not wired to a release route. A caller must
fetch the private input through a service-only, owner/session-scoped RPC and
atomically bind the returned identities to the release in the database. Raw
responses and template specs must never be returned to a browser or export.
"""
import json
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from psychometric import score_responses, source_kind, source_template, validate_responses


class PrivatePsychometricVersion(BaseModel):
    """A server-only RPC result; never serialize this object to an API client."""
    model_config = ConfigDict(extra="forbid")
    client_id: UUID
    job_id: UUID
    owner_id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    assignment_id: UUID
    template_id: UUID
    template_version: int = Field(strict=True, ge=1, le=2147483647)
    template_kind: Literal["integrated", "leadership", "saboteur"]
    layer: Literal["foundation", "management", "executive"]
    source_version: str = Field(strict=True, min_length=1, max_length=100)
    response_version: int = Field(strict=True, ge=1, le=100)
    link_revision: int = Field(strict=True, ge=0, le=9007199254740991)
    status: Literal["completed"]
    submitted_at: AwareDatetime
    spec: dict
    responses: list = Field(max_length=100)
    result: dict


def _canonical(value):
    # Distinguishes booleans from 0/1, as well as NaN and non-JSON objects.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def validate_private_psychometric_version(raw, *, client_id, job_id, owner_id, candidate_kind, candidate_id):
    """Validate the submitted answers against the pinned source; return an allowlist.

    This alone does not authorize access or prove freshness. An independently
    protected DB transaction must bind its IDs, revision and immutable response
    version to the review and release before this result can be used.
    """
    try:
        entry = PrivatePsychometricVersion.model_validate(raw)
        if (entry.client_id != UUID(str(client_id)) or entry.job_id != UUID(str(job_id))
                or entry.owner_id != UUID(str(owner_id)) or entry.candidate_kind != candidate_kind
                or entry.candidate_id != UUID(str(candidate_id))):
            raise ValueError("Invalid assessment scope")
        expected = source_template(entry.layer, entry.template_kind, entry.source_version)
        if _canonical(entry.spec) != _canonical(expected):
            raise ValueError("Invalid captured source")
        checked = validate_responses(expected, entry.responses)
        computed = score_responses(expected, checked)
        if _canonical(computed) != _canonical(entry.result):
            raise ValueError("Invalid captured scoring")
        # Output contains only the result the recruiter is entitled to inspect,
        # not answers, questions, template keys, tokens or private source data.
        return {
            "assignment_id": str(entry.assignment_id), "candidate_kind": entry.candidate_kind,
            "candidate_id": str(entry.candidate_id), "template_id": str(entry.template_id),
            "template_version": entry.template_version, "template_kind": entry.template_kind,
            "layer": entry.layer, "source_version": entry.source_version,
            "source_kind": source_kind(entry.source_version), "response_version": entry.response_version,
            "link_revision": entry.link_revision, "status": entry.status,
            "submitted_at": entry.submitted_at.isoformat(), "result": computed,
            "validation_version": 1,
        }
    except (ValueError, TypeError, KeyError, OverflowError):
        # Exception messages must not contain any candidate or private source text.
        raise ValueError("Psychometric capture could not be validated.") from None

# These bounded projection types are intentionally independent of the live
# source registry: a previously attested release can be read after the private
# bank is removed. They validate shape and arithmetic, while source attribution
# must have been verified by the service-side attestation at release time.
from decimal import Decimal, ROUND_HALF_UP
from pydantic import field_validator, model_validator
from interviews import InterviewRecord


class CapturedDimension(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(strict=True, min_length=1, max_length=100)
    dimension: str = Field(strict=True, min_length=1, max_length=120)
    score: int = Field(strict=True, ge=1, le=4)


class CapturedLeadership(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raw_score: int = Field(strict=True, ge=10, le=40)
    core_index: float = Field(strict=True, ge=0, le=100, allow_inf_nan=False)
    comparison_index: float = Field(strict=True, ge=0, le=10, allow_inf_nan=False)
    band: Literal["Strong", "Solid", "Developing", "Concern"]
    dimensions: list[CapturedDimension] = Field(min_length=10, max_length=10)

    @model_validator(mode="after")
    def validate_computation(self):
        if len({x.item_id for x in self.dimensions}) != 10 or self.raw_score != sum(x.score for x in self.dimensions):
            raise ValueError("Invalid captured dimensions.")
        exact = Decimal(self.raw_score - 10) * Decimal(100) / Decimal(30)
        rounded = lambda x: float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        band = "Strong" if exact >= 80 else "Solid" if exact >= 60 else "Developing" if exact >= 40 else "Concern"
        if self.core_index != rounded(exact) or self.comparison_index != rounded(exact / 10) or self.band != band:
            raise ValueError("Invalid captured leadership scoring.")
        return self


class CapturedPattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pattern: str = Field(strict=True, min_length=1, max_length=120)
    rating: int = Field(strict=True, ge=1, le=5)
    band: Literal["Low", "Mild", "Moderate", "Strong"]

    @model_validator(mode="after")
    def validate_band(self):
        if self.band != {1:"Low",2:"Low",3:"Mild",4:"Moderate",5:"Strong"}[self.rating]:
            raise ValueError("Invalid captured pattern band.")
        return self


class CapturedJudge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: int = Field(strict=True, ge=1, le=5)
    band: Literal["Low", "Mild", "Moderate", "Strong"]


class CapturedSaboteur(BaseModel):
    model_config = ConfigDict(extra="forbid")
    judge: CapturedJudge
    patterns: list[CapturedPattern] = Field(min_length=10, max_length=10)
    top_patterns: list[str] = Field(max_length=2)
    ties_unresolved: bool = Field(strict=True)
    no_dominant_pattern: bool = Field(strict=True)
    confidence: Literal["Indicative"]

    def validate_for_source(self, source_kind_value):
        if len({p.pattern for p in self.patterns}) != 10:
            raise ValueError("Invalid captured patterns.")
        name = "Demo Judge" if source_kind_value == "fictional_demo" else "Judge"
        judges = [p for p in self.patterns if p.pattern == name]
        if len(judges) != 1 or (self.judge.rating, self.judge.band) != (judges[0].rating, judges[0].band):
            raise ValueError("Invalid captured judge.")
        others = sorted((p for p in self.patterns if p.pattern != name), key=lambda p: (-p.rating, p.pattern))
        no_dominant = others[0].rating <= 3
        ties = not no_dominant and (others[0].rating == others[1].rating or others[1].rating == others[2].rating)
        top = [] if ties or no_dominant else [x.pattern for x in others[:2]]
        if (self.no_dominant_pattern, self.ties_unresolved, self.top_patterns) != (no_dominant, ties, top):
            raise ValueError("Invalid captured pattern summary.")


class CapturedPsychometricResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    source: str = Field(strict=True, min_length=1, max_length=200)
    source_version: str = Field(strict=True, min_length=1, max_length=100)
    layer: Literal["foundation", "management", "executive"]
    validity: str = Field(strict=True, min_length=1, max_length=200)
    leadership: CapturedLeadership | None
    saboteur: CapturedSaboteur | None

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_schema_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("Invalid captured schema version.")
        return value


class CapturedPsychometric(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignment_id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    template_id: UUID
    template_version: int = Field(strict=True, ge=1, le=2147483647)
    template_kind: Literal["integrated", "leadership", "saboteur"]
    layer: Literal["foundation", "management", "executive"]
    source_version: str = Field(strict=True, min_length=1, max_length=100)
    source_kind: Literal["fictional_demo", "authorized_private"]
    response_version: int = Field(strict=True, ge=1, le=100)
    link_revision: int = Field(strict=True, ge=0, le=9007199254740991)
    status: Literal["completed"]
    submitted_at: AwareDatetime
    result: CapturedPsychometricResult
    validation_version: Literal[1]

    @field_validator("validation_version", mode="before")
    @classmethod
    def strict_validation_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("Invalid captured validation version.")
        return value

    @model_validator(mode="after")
    def valid_identity(self):
        sources = {"fictional-demo-v1": ("fictional_demo", "Fictional demonstration only; not validated; not for hiring"),
                   "ai-by-ai-2026-12-v1": ("authorized_private", "Indicative; not validated")}
        if sources.get(self.source_version) != (self.source_kind, self.result.validity):
            raise ValueError("Unknown captured psychometric source.")
        if self.result.source_version != self.source_version or self.result.layer != self.layer:
            raise ValueError("Invalid captured source provenance.")
        if (self.result.leadership is not None, self.result.saboteur is not None) != {
            "integrated": (True, True), "leadership": (True, False), "saboteur": (False, True)}[self.template_kind]:
            raise ValueError("Invalid captured assessment kind.")
        if self.result.saboteur:
            self.result.saboteur.validate_for_source(self.source_kind)
        return self


def validate_interview_capture(raw, *, owner_id, candidate_kind, candidate_id):
    """Validate frozen interview scope and audit attribution."""
    try:
        item = InterviewRecord.model_validate(raw)
        owner, candidate = UUID(str(owner_id)), UUID(str(candidate_id))
        if (item.candidate_kind != candidate_kind or item.candidate_id != candidate
                or item.created_by != owner or item.updated_by != owner or item.framework_approved_by != owner):
            raise ValueError("Invalid interview capture scope.")
        return item
    except (ValueError, TypeError):
        raise ValueError("Interview capture could not be validated.") from None

class AssessmentBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID | None
    override_watermark: int = Field(strict=True, ge=0, le=9007199254740991)


class InterviewBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    revision: int = Field(strict=True, ge=1, le=2147483647)


class PsychometricBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: UUID
    job_id: UUID
    owner_id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    assignment_id: UUID
    template_id: UUID
    template_version: int = Field(strict=True, ge=1, le=2147483647)
    template_kind: Literal["integrated", "leadership", "saboteur"]
    layer: Literal["foundation", "management", "executive"]
    source_version: str = Field(strict=True, min_length=1, max_length=100)
    response_version: int = Field(strict=True, ge=0, le=100)
    link_revision: int = Field(strict=True, ge=0, le=9007199254740991)
    status: Literal["completed", "pending", "revoked"]

    @model_validator(mode="after")
    def completed_has_response(self):
        if self.status == "completed" and self.response_version == 0:
            raise ValueError("Invalid completed assessment.")
        return self


class CandidateCaptureBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["apply", "hunt"]
    id: UUID
    assessment_watermark: AssessmentBinding
    content_sha256: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    interview_captured: bool = Field(strict=True)
    psychometric_captured: bool = Field(strict=True)
    interviews: list[InterviewBinding] = Field(max_length=10)
    psychometric: list[PsychometricBinding] = Field(max_length=10)

    @model_validator(mode="after")
    def unique_bindings(self):
        if len({x.id for x in self.interviews}) != len(self.interviews):
            raise ValueError("Duplicate interview binding.")
        if len({x.assignment_id for x in self.psychometric}) != len(self.psychometric):
            raise ValueError("Duplicate assessment binding.")
        if not self.interview_captured and self.interviews:
            raise ValueError("Invalid interview capture state.")
        if not self.psychometric_captured and self.psychometric:
            raise ValueError("Invalid assessment capture state.")
        return self


def validate_capture_binding(raw, item, *, client_id, job_id, owner_id):
    """Allowlist the only fingerprint fields that may be sent to the browser."""
    try:
        binding = CandidateCaptureBinding.model_validate(raw)
        if (binding.kind != item.kind or binding.id != item.id
                or binding.interview_captured != ("interviews" in item.model_fields_set)
                or binding.psychometric_captured != ("psychometric" in item.model_fields_set)):
            raise ValueError("Invalid capture scope.")
        expected_aid = item.assessment.assessment_id if item.assessment else None
        expected_watermark = max((x.event_id for x in item.assessment.overrides), default=0) if item.assessment else 0
        if (binding.assessment_watermark.assessment_id != expected_aid or
                binding.assessment_watermark.override_watermark != expected_watermark):
            raise ValueError("Invalid assessment binding.")
        if {(x.id, x.revision) for x in binding.interviews} != {(x.id, x.revision) for x in item.interviews or []}:
            raise ValueError("Invalid interview binding.")
        if any((str(x.client_id),str(x.job_id),str(x.owner_id),x.candidate_kind,x.candidate_id)
               != (str(client_id),str(job_id),str(owner_id),item.kind,item.id) for x in binding.psychometric):
            raise ValueError("Invalid assessment scope.")
        expected = {x.assignment_id: x for x in item.psychometric or []}
        found = {x.assignment_id: x for x in binding.psychometric if x.status == "completed"}
        if expected.keys() != found.keys():
            raise ValueError("Invalid assessment selection.")
        fields = ("candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer",
                  "source_version", "response_version", "link_revision", "status")
        if any(any(getattr(expected[key], field) != getattr(value, field) for field in fields) for key, value in found.items()):
            raise ValueError("Invalid assessment binding.")
        return binding.model_dump(mode="json")
    except (ValueError, TypeError):
        raise ValueError("Shortlist review binding could not be validated.") from None
