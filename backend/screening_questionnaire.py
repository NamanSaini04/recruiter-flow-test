from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from competency_framework import CompetencyFramework


CompetencyName = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=120,
    ),
]

QuestionText = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=500,
    ),
]

EvaluationGuidance = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=1000,
    ),
]


class ScreeningQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competency_name: CompetencyName
    question: QuestionText
    evaluation_guidance: EvaluationGuidance


class ScreeningQuestionnaire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[ScreeningQuestion] = Field(
        min_length=1,
        max_length=20,
    )

    @model_validator(mode="after")
    def reject_duplicate_questions(self):
        seen = set()

        for item in self.questions:
            normalized = " ".join(
                item.question.split()
            ).casefold()

            if normalized in seen:
                raise ValueError(
                    "Duplicate screening questions are not allowed."
                )

            seen.add(normalized)

        return self


def validate_questionnaire_for_framework(
    questionnaire: ScreeningQuestionnaire,
    framework: CompetencyFramework,
) -> ScreeningQuestionnaire:

    approved_names = {
        item.name
        for item in framework.competencies
    }

    question_names = {
        item.competency_name
        for item in questionnaire.questions
    }

    unknown = question_names - approved_names

    if unknown:
        raise ValueError(
            "Questions reference unknown competencies: "
            + ", ".join(sorted(unknown))
        )

    missing = approved_names - question_names

    if missing:
        raise ValueError(
            "Questions are missing for competencies: "
            + ", ".join(sorted(missing))
        )

    return questionnaire