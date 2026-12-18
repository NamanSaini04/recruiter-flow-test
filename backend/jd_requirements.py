from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)


Requirement = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=300,
        strict=True,
    ),
]

RequirementList = Annotated[
    list[Requirement],
    Field(max_length=30),
]


class JDRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    must_have: RequirementList
    nice_to_have: RequirementList
    years_of_experience: RequirementList
    industries: RequirementList
    certifications: RequirementList
    languages: RequirementList

class JDExtractionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_description: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=10000,
            strict=True,
        ),
    ]