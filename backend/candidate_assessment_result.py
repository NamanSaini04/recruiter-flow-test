from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from competency_framework import CompetencyFramework


Score = Annotated[
    int,
    Field(strict=True, ge=0, le=100),
]

QuestionId = Annotated[
    int,
    Field(strict=True, ge=1, le=20),
]

ShortText = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=500,
    ),
]


class AssessmentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["cv", "screening", "recruiter_submitted_unverified"]
    question_id: QuestionId | None
    quote: ShortText

    @model_validator(mode="after")
    def validate_source(self):

        if self.source == "cv" and self.question_id is not None:
            raise ValueError(
                "CV evidence cannot reference a screening question."
            )

        if self.source == "screening" and self.question_id is None:
            raise ValueError(
                "Screening evidence requires a question ID."
            )

        if self.source == "recruiter_submitted_unverified" and self.question_id is not None:
            raise ValueError("Recruiter-submitted evidence cannot reference a screening question.")

        return self


class CompetencyAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competency_name: Annotated[
        str,
        StringConstraints(
            strict=True,
            strip_whitespace=True,
            min_length=1,
            max_length=120,
        ),
    ]

    score: Score | None

    evidence: list[AssessmentEvidence] = Field(
        max_length=5,
    )

    rationale: Annotated[
        str,
        StringConstraints(
            strict=True,
            strip_whitespace=True,
            min_length=1,
            max_length=1000,
        ),
    ]

    missing_evidence: list[ShortText] = Field(
        max_length=5,
    )

    @model_validator(mode="after")
    def validate_assessment(self):

        if self.score is not None and not self.evidence:
            raise ValueError(
                "A score requires supporting evidence."
            )

        if self.score is None and not self.missing_evidence:
            raise ValueError(
                "An unavailable score requires a missing evidence explanation."
            )

        return self


class CandidateAssessmentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competencies: list[CompetencyAssessment] = Field(
        min_length=1,
        max_length=10,
    )

    @model_validator(mode="after")
    def reject_duplicate_competencies(self):

        names = [
            item.competency_name
            for item in self.competencies
        ]

        if len(names) != len(set(names)):
            raise ValueError(
                "Duplicate competency assessments are not allowed."
            )

        return self


def validate_assessment_for_framework(
    assessment: CandidateAssessmentResult,
    framework: CompetencyFramework,
    *, allowed_sources=frozenset(("cv", "screening")),
) -> CandidateAssessmentResult:

    expected = {
        item.name
        for item in framework.competencies
    }

    actual = {
        item.competency_name
        for item in assessment.competencies
    }

    if actual != expected:
        raise ValueError(
            "Assessment must match the approved competency framework."
        )

    if any(evidence.source not in allowed_sources
           for competency in assessment.competencies for evidence in competency.evidence):
        raise ValueError("Assessment contains an unsupported evidence source.")

    return assessment

def validate_assessment_sources(
    assessment,
    framework,
    questionnaire,
    answers,
    cv_text,
):
    """Verify assessment evidence against submitted sources."""

    from candidate_assessment import build_screening_evidence

    validate_assessment_for_framework(
        assessment,
        framework,
    )

    if cv_text is not None and not isinstance(cv_text, str):
        raise ValueError("Invalid CV text.")

    screening_evidence = build_screening_evidence(
        framework,
        questionnaire,
        answers,
    )

    for competency in assessment.competencies:

        answer_lookup = {
            item["question_id"]: item["answer"]
            for item in screening_evidence[
                competency.competency_name
            ]
        }

        seen = set()

        for evidence in competency.evidence:

            reference = (
                evidence.source,
                evidence.question_id,
                evidence.quote,
            )

            if reference in seen:
                raise ValueError("Duplicate evidence reference.")

            seen.add(reference)

            if evidence.source == "cv":

                if not cv_text or evidence.quote not in cv_text:
                    raise ValueError(
                        "CV evidence could not be verified."
                    )

            else:

                answer = answer_lookup.get(
                    evidence.question_id
                )

                if answer is None:
                    raise ValueError(
                        "Screening evidence references an incorrect question."
                    )

                if evidence.quote not in answer:
                    raise ValueError(
                        "Screening evidence could not be verified."
                    )

    return assessment
