import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

from candidate_assessment_result import (
    AssessmentEvidence,
    CandidateAssessmentResult,
    validate_assessment_for_framework,
)

from candidate_assessment import calculate_framework_score
from competency_framework import CompetencyFramework


@pytest.fixture
def framework():
    return CompetencyFramework(
        competencies=[
            {
                "name": "Python",
                "description": "Analyse data.",
                "weight": 60,
            },
            {
                "name": "SQL",
                "description": "Query data.",
                "weight": 40,
            },
        ]
    )


@pytest.fixture
def assessment_data():
    return {
        "competencies": [
            {
                "competency_name": "Python",
                "score": 80,
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 1,
                        "quote": "Cleaned data using Pandas.",
                    }
                ],
                "rationale": "Relevant data cleaning evidence.",
                "missing_evidence": [],
            },
            {
                "competency_name": "SQL",
                "score": None,
                "evidence": [],
                "rationale": "Insufficient evidence.",
                "missing_evidence": [
                    "Provide a relevant SQL query example."
                ],
            },
        ]
    }


def test_valid_assessment(framework, assessment_data):

    result = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    validate_assessment_for_framework(result, framework)

    scores = {
        item.competency_name: item.score
        for item in result.competencies
    }

    assert calculate_framework_score(
        framework,
        scores,
    ) == {
        "score": None,
        "coverage": 60.0,
    }


@pytest.mark.parametrize(
    "score",
    [-1, 101, "80", True, 80.5],
)
def test_invalid_score(assessment_data, score):

    assessment_data["competencies"][0]["score"] = score

    with pytest.raises(ValidationError):
        CandidateAssessmentResult.model_validate(
            assessment_data
        )


def test_score_requires_evidence(assessment_data):

    assessment_data["competencies"][0]["evidence"] = []

    with pytest.raises(ValidationError):
        CandidateAssessmentResult.model_validate(
            assessment_data
        )


def test_missing_score_requires_explanation(assessment_data):

    assessment_data["competencies"][1]["missing_evidence"] = []

    with pytest.raises(ValidationError):
        CandidateAssessmentResult.model_validate(
            assessment_data
        )


@pytest.mark.parametrize(
    "source,question_id",
    [
        ("cv", 1),
        ("screening", None),
        ("screening", 0),
        ("unknown", 1),
    ],
)
def test_invalid_evidence_reference(source, question_id):

    with pytest.raises(ValidationError):
        AssessmentEvidence(
            source=source,
            question_id=question_id,
            quote="Synthetic evidence.",
        )


def test_duplicate_competency(assessment_data):

    assessment_data["competencies"][1][
        "competency_name"
    ] = "Python"

    with pytest.raises(ValidationError):
        CandidateAssessmentResult.model_validate(
            assessment_data
        )


def test_unknown_competency(framework, assessment_data):

    assessment_data["competencies"][1][
        "competency_name"
    ] = "Excel"

    result = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    with pytest.raises(ValueError):
        validate_assessment_for_framework(
            result, framework
        )


def test_automatic_decision_not_allowed(assessment_data):

    assessment_data["decision"] = "reject"

    with pytest.raises(ValidationError):
        CandidateAssessmentResult.model_validate(
            assessment_data
        )

from candidate_applications import CandidateAnswer
from screening_questionnaire import ScreeningQuestionnaire

from candidate_assessment_result import (
    validate_assessment_sources,
)


@pytest.fixture
def assessment_sources():

    return {
        "questionnaire": ScreeningQuestionnaire(
            questions=[
                {
                    "competency_name": "Python",
                    "question": "Describe a Python project.",
                    "evaluation_guidance": "Look for data cleaning.",
                },
                {
                    "competency_name": "SQL",
                    "question": "Describe a SQL project.",
                    "evaluation_guidance": "Look for joins.",
                },
            ]
        ),
        "answers": [
            CandidateAnswer(
                question_id=1,
                answer="Cleaned data using Pandas.",
            ),
            CandidateAnswer(
                question_id=2,
                answer="Joined customer and sales tables.",
            ),
        ],
        "cv_text": "Experienced in Python and SQL.",
    }


def test_valid_screening_reference(
    framework, assessment_data, assessment_sources
):
    assessment = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    assert validate_assessment_sources(
        assessment,
        framework,
        **assessment_sources,
    ) == assessment


def test_valid_cv_reference(
    framework, assessment_data, assessment_sources
):
    assessment_data["competencies"][0]["evidence"] = [
        {
            "source": "cv",
            "question_id": None,
            "quote": "Experienced in Python",
        }
    ]

    assessment = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    assert validate_assessment_sources(
        assessment,
        framework,
        **assessment_sources,
    ) == assessment


@pytest.mark.parametrize(
    "question_id,quote",
    [
        (1, "Fabricated project experience."),
        (1, "Look for data cleaning."),
        (1, "Describe a Python project."),
        (2, "Joined customer and sales tables."),
        (3, "Cleaned data using Pandas."),
    ],
)
def test_invalid_screening_reference(
    framework,
    assessment_data,
    assessment_sources,
    question_id,
    quote,
):
    assessment_data["competencies"][0]["evidence"] = [
        {
            "source": "screening",
            "question_id": question_id,
            "quote": quote,
        }
    ]

    assessment = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    with pytest.raises(ValueError):
        validate_assessment_sources(
            assessment,
            framework,
            **assessment_sources,
        )


@pytest.mark.parametrize(
    "cv_text",
    [
        None,
        "No matching text.",
    ],
)
def test_invalid_cv_reference(
    framework,
    assessment_data,
    assessment_sources,
    cv_text,
):
    assessment_sources["cv_text"] = cv_text

    assessment_data["competencies"][0]["evidence"] = [
        {
            "source": "cv",
            "question_id": None,
            "quote": "Experienced in Python",
        }
    ]

    assessment = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    with pytest.raises(ValueError):
        validate_assessment_sources(
            assessment,
            framework,
            **assessment_sources,
        )


def test_duplicate_evidence(
    framework, assessment_data, assessment_sources
):
    evidence = assessment_data["competencies"][0]["evidence"]

    evidence.append(evidence[0].copy())

    assessment = CandidateAssessmentResult.model_validate(
        assessment_data
    )

    with pytest.raises(ValueError):
        validate_assessment_sources(
            assessment,
            framework,
            **assessment_sources,
        )