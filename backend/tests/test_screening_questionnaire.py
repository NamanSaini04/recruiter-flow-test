import sys
from pathlib import Path

import pytest

from pydantic import ValidationError

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]),
)

from competency_framework import CompetencyFramework

from screening_questionnaire import (
    ScreeningQuestionnaire,
    validate_questionnaire_for_framework,
)

def framework():
    return CompetencyFramework.model_validate({
        "competencies": [
            {
                "name": "Python",
                "description": "Python programming skills.",
                "weight": 60,
            },
            {
                "name": "SQL",
                "description": "Database querying skills.",
                "weight": 40,
            },
        ]
    })


def payload():
    return {
        "questions": [
            {
                "competency_name": "Python",
                "question": "Describe a Python project.",
                "evaluation_guidance": (
                    "Look for relevant implementation experience."
                ),
            },
            {
                "competency_name": "SQL",
                "question": "Explain how you optimise SQL queries.",
                "evaluation_guidance": (
                    "Look for indexing and query analysis knowledge."
                ),
            },
        ]
    }


def test_valid_questionnaire():
    result = ScreeningQuestionnaire.model_validate(payload())

    assert result.model_dump() == payload()

    assert validate_questionnaire_for_framework(
        result, framework()
    ) is result


def test_question_fields_are_trimmed():
    data = payload()

    data["questions"][0]["competency_name"] = " Python "
    data["questions"][0]["question"] = " Describe a project. "
    data["questions"][0]["evaluation_guidance"] = " Relevant evidence. "

    result = ScreeningQuestionnaire.model_validate(data)

    assert result.questions[0].competency_name == "Python"
    assert result.questions[0].question == "Describe a project."
    assert result.questions[0].evaluation_guidance == "Relevant evidence."


@pytest.mark.parametrize(
    "field,value",
    [
        ("competency_name", ""),
        ("competency_name", "x" * 121),
        ("question", "   "),
        ("question", "x" * 501),
        ("question", 123),
        ("evaluation_guidance", ""),
        ("evaluation_guidance", "x" * 1001),
    ],
)
def test_invalid_question_fields(field, value):
    data = payload()

    data["questions"][0][field] = value

    with pytest.raises(ValidationError):
        ScreeningQuestionnaire.model_validate(data)


@pytest.mark.parametrize("count", [0, 21])
def test_invalid_questionnaire_size(count):
    data = {
        "questions": [
            {
                "competency_name": "Python",
                "question": f"Describe experience number {i}.",
                "evaluation_guidance": "Look for relevant evidence.",
            }
            for i in range(count)
        ]
    }

    with pytest.raises(ValidationError):
        ScreeningQuestionnaire.model_validate(data)


def test_duplicate_questions_rejected():
    data = payload()

    duplicate = dict(data["questions"][0])
    duplicate["question"] = " DESCRIBE A   PYTHON PROJECT. "

    data["questions"].append(duplicate)

    with pytest.raises(ValidationError):
        ScreeningQuestionnaire.model_validate(data)


@pytest.mark.parametrize("target", ["root", "question"])
def test_extra_fields_rejected(target):
    data = payload()

    if target == "root":
        data["approved"] = True
    else:
        data["questions"][0]["unexpected"] = True

    with pytest.raises(ValidationError):
        ScreeningQuestionnaire.model_validate(data)


def test_unknown_competency_rejected():
    data = payload()
    data["questions"][0]["competency_name"] = "Java"

    questionnaire = ScreeningQuestionnaire.model_validate(data)

    with pytest.raises(ValueError, match="unknown competencies"):
        validate_questionnaire_for_framework(
            questionnaire,
            framework(),
        )


def test_missing_competency_rejected():
    data = payload()
    data["questions"].pop()

    questionnaire = ScreeningQuestionnaire.model_validate(data)

    with pytest.raises(ValueError, match="missing for competencies"):
        validate_questionnaire_for_framework(
            questionnaire,
            framework(),
        )


def test_multiple_questions_per_competency_allowed():
    data = payload()

    data["questions"].append({
        "competency_name": "Python",
        "question": "How do you test Python applications?",
        "evaluation_guidance": "Look for practical testing experience.",
    })

    questionnaire = ScreeningQuestionnaire.model_validate(data)

    result = validate_questionnaire_for_framework(
        questionnaire,
        framework(),
    )

    assert len(result.questions) == 3