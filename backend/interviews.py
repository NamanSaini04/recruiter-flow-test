"""Owner-recorded interview input and captured-version validation.

Ratings are entered by a person against evidence and are not a validated rubric,
an AI score, a candidate ranking, or a hiring decision.
"""
import re
import unicodedata
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from competency_framework import CompetencyFramework


def safe_text(value: str, *, required: bool = False) -> str:
    if any(unicodedata.category(ch) in ("Cc", "Cf") and ch not in "\n\t" for ch in value):
        raise ValueError("Text contains unsupported control characters.")
    if required and not value.strip():
        raise ValueError("A visible value is required.")
    return value


def explicit_schedule(value):
    # Never interpret a timezone-free value in the server's local timezone.
    if not isinstance(value, str) or value.endswith("-00:00") or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:0\d|1[0-3]):[0-5]\d|[+-]14:00)", value
    ):
        raise ValueError("Schedule must include an explicit timezone.")
    return value


class InterviewQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    competency_name: str = Field(strict=True, min_length=1, max_length=120)
    question: str = Field(strict=True, min_length=1, max_length=1000)

    @field_validator("competency_name", "question")
    @classmethod
    def required_text(cls, value):
        return safe_text(value, required=True)


class InterviewAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: UUID
    answer: str = Field(strict=True, min_length=1, max_length=2000)

    @field_validator("answer")
    @classmethod
    def required_text(cls, value):
        return safe_text(value, required=True)


class InterviewEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competency_name: str = Field(strict=True, min_length=1, max_length=120)
    rating: int | None = Field(strict=True, ge=0, le=100)
    evidence: str = Field(strict=True, max_length=2000)
    note: str = Field(strict=True, max_length=2000)

    @field_validator("competency_name")
    @classmethod
    def required_competency(cls, value):
        return safe_text(value, required=True)

    @field_validator("evidence", "note")
    @classmethod
    def optional_text(cls, value):
        return safe_text(value)

    @model_validator(mode="after")
    def evidence_for_rating(self):
        if self.rating is not None and not self.evidence.strip():
            raise ValueError("A human-entered rating requires supporting evidence.")
        return self


class InterviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interview_id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    expected_framework_revision: int = Field(strict=True, ge=0, le=2147483647)
    scheduled_at: AwareDatetime
    duration_minutes: int = Field(strict=True, ge=1, le=480)
    interviewer_name: str = Field(strict=True, min_length=1, max_length=150)
    questions: list[InterviewQuestion] = Field(min_length=1, max_length=30)

    _scheduled = field_validator("scheduled_at", mode="before")(explicit_schedule)

    @field_validator("interviewer_name")
    @classmethod
    def required_interviewer(cls, value):
        if value != value.strip():
            raise ValueError("Interviewer name must not have surrounding whitespace.")
        return safe_text(value, required=True)

    @model_validator(mode="after")
    def unique_questions(self):
        if len({q.id for q in self.questions}) != len(self.questions):
            raise ValueError("Duplicate question ID.")
        return self


class InterviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=1, le=2147483646)
    status: Literal["scheduled", "completed", "cancelled"]
    scheduled_at: AwareDatetime
    duration_minutes: int = Field(strict=True, ge=1, le=480)
    interviewer_name: str = Field(strict=True, min_length=1, max_length=150)
    notes: str = Field(strict=True, max_length=4000)
    answers: list[InterviewAnswer] = Field(max_length=30)
    evaluations: list[InterviewEvaluation] = Field(max_length=10)

    _scheduled = field_validator("scheduled_at", mode="before")(explicit_schedule)

    @field_validator("interviewer_name")
    @classmethod
    def required_interviewer(cls, value):
        if value != value.strip():
            raise ValueError("Interviewer name must not have surrounding whitespace.")
        return safe_text(value, required=True)

    @field_validator("notes")
    @classmethod
    def optional_notes(cls, value):
        return safe_text(value)

    @model_validator(mode="after")
    def unique_items(self):
        if len({a.question_id for a in self.answers}) != len(self.answers):
            raise ValueError("Duplicate answer.")
        if len({e.competency_name for e in self.evaluations}) != len(self.evaluations):
            raise ValueError("Duplicate competency evaluation.")
        return self


class InterviewRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    status: Literal["scheduled", "completed", "cancelled"]
    revision: int = Field(strict=True, ge=1, le=2147483647)
    scheduled_at: AwareDatetime
    duration_minutes: int = Field(strict=True, ge=1, le=480)
    interviewer_name: str = Field(strict=True, min_length=1, max_length=150)
    notes: str = Field(strict=True, max_length=4000)
    questions: list[InterviewQuestion] = Field(min_length=1, max_length=30)
    answers: list[InterviewAnswer] = Field(max_length=30)
    evaluations: list[InterviewEvaluation] = Field(max_length=10)
    framework_revision: int = Field(strict=True, ge=0, le=2147483647)
    framework: CompetencyFramework
    framework_approved_at: AwareDatetime
    framework_approved_by: UUID
    created_by: UUID
    created_at: AwareDatetime
    updated_by: UUID
    updated_at: AwareDatetime

    @field_validator("interviewer_name")
    @classmethod
    def required_interviewer(cls, value):
        if value != value.strip():
            raise ValueError("Interviewer name must not have surrounding whitespace.")
        return safe_text(value, required=True)

    @field_validator("notes")
    @classmethod
    def optional_notes(cls, value):
        return safe_text(value)

    @model_validator(mode="after")
    def valid_captured_data(self):
        names = {c.name for c in self.framework.competencies}
        qids = {q.id for q in self.questions}
        if len(qids) != len(self.questions) or {q.competency_name for q in self.questions} != names:
            raise ValueError("Guide must cover the captured competency framework.")
        if len({a.question_id for a in self.answers}) != len(self.answers) or any(a.question_id not in qids for a in self.answers):
            raise ValueError("Answers must refer to distinct guide questions.")
        if len({e.competency_name for e in self.evaluations}) != len(self.evaluations) or any(e.competency_name not in names for e in self.evaluations):
            raise ValueError("Evaluations must refer to distinct captured competencies.")
        if self.updated_at < self.created_at:
            raise ValueError("Invalid interview timestamps.")
        if self.framework_approved_by != self.created_by:
            raise ValueError("Invalid framework approval attribution.")
        return self
