from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


class CompetencySuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=120,
        ),
    ]

    description: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=500,
        ),
    ]


class Competency(CompetencySuggestion):
    weight: int = Field(
        ge=1,
        le=100,
        strict=True,
    )


class CompetencyFramework(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competencies: list[Competency] = Field(
        min_length=1,
        max_length=10,
    )

    @model_validator(mode="after")
    def validate_framework(self):

        names = [
            " ".join(item.name.split()).casefold()
            for item in self.competencies
        ]

        if len(names) != len(set(names)):
            raise ValueError(
                "Competency names must be unique."
            )

        total = sum(
            item.weight
            for item in self.competencies
        )

        if total != 100:
            raise ValueError(
                "Total competency weight must equal 100."
            )

        return self


class CompetencySuggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competencies: list[CompetencySuggestion] = Field(
        max_length=7,
    )


def allocate_equal_weights(count: int) -> list[int]:

    if type(count) is not int or not 1 <= count <= 10:
        raise ValueError(
            "Competency count must be an integer between 1 and 10."
        )

    base_weight, remainder = divmod(100, count)

    return [
        base_weight + (1 if i < remainder else 0)
        for i in range(count)
    ]

class CompetencyApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )