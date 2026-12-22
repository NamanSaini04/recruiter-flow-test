import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from candidate_applications import CandidateAnswer
from candidate_assessment import build_screening_evidence
from competency_framework import CompetencyFramework
from screening_questionnaire import ScreeningQuestionnaire

@pytest.fixture
def framework():
    return CompetencyFramework(
        competencies=[
            {
                "name": "Python",
                "description": "Analyse business data.",
                "weight": 60,
            },
            {
                "name": "SQL",
                "description": "Query business data.",
                "weight": 40,
            },
        ]
    )


@pytest.fixture
def questionnaire():
    return ScreeningQuestionnaire(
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
            {
                "competency_name": "Python",
                "question": "Describe an automation task.",
                "evaluation_guidance": "Look for reusable code.",
            },
        ]
    )


@pytest.fixture
def answers():
    return [
        CandidateAnswer(
            question_id=1,
            answer="Cleaned a sales dataset using Pandas.",
        ),
        CandidateAnswer(
            question_id=2,
            answer="Joined customer and sales tables.",
        ),
        CandidateAnswer(
            question_id=3,
            answer="Automated monthly reporting.",
        ),
    ]


def test_screening_evidence_mapping(
    framework, questionnaire, answers
):
    result = build_screening_evidence(
        framework, questionnaire, answers
    )

    assert list(result) == ["Python", "SQL"]

    assert result["Python"] == [
        {
            "question_id": 1,
            "question": "Describe a Python project.",
            "evaluation_guidance": "Look for data cleaning.",
            "answer": "Cleaned a sales dataset using Pandas.",
        },
        {
            "question_id": 3,
            "question": "Describe an automation task.",
            "evaluation_guidance": "Look for reusable code.",
            "answer": "Automated monthly reporting.",
        },
    ]

    assert result["SQL"] == [
        {
            "question_id": 2,
            "question": "Describe a SQL project.",
            "evaluation_guidance": "Look for joins.",
            "answer": "Joined customer and sales tables.",
        }
    ]


@pytest.mark.parametrize(
    "ids",
    [
        [],
        [1, 2],
        [1, 1, 3],
        [1, 3, 2],
        [1, 2, 4],
    ],
)
def test_invalid_answer_identifiers(
    framework, questionnaire, ids
):
    invalid_answers = [
        CandidateAnswer(question_id=i, answer="Test answer")
        for i in ids
    ]

    with pytest.raises(ValueError):
        build_screening_evidence(
            framework, questionnaire, invalid_answers
        )


@pytest.mark.parametrize("competency_name", ["Python", "Excel"])
def test_questionnaire_framework_mismatch(
    framework, questionnaire, answers, competency_name
):
    data = questionnaire.model_dump()
    data["questions"][1]["competency_name"] = competency_name

    invalid_questionnaire = ScreeningQuestionnaire.model_validate(
        data
    )

    with pytest.raises(ValueError):
        build_screening_evidence(
            framework, invalid_questionnaire, answers
        )


def test_rejects_unvalidated_answers(
    framework, questionnaire, answers
):
    raw_answers = [
        answer.model_dump() for answer in answers
    ]

    with pytest.raises(ValueError):
        build_screening_evidence(
            framework, questionnaire, raw_answers
        )