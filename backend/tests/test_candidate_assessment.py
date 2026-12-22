import pytest

from backend.candidate_assessment import (
    calculate_weighted_score,
)

from backend.competency_framework import CompetencyFramework
from backend.candidate_assessment import calculate_framework_score

def test_weighted_score():
    result = calculate_weighted_score(
        {"sql": 40, "python": 60},
        {"sql": 80, "python": 90},
    )

    assert result["score"] == 86
    assert result["coverage"] == 100


def test_equal_weights():
    result = calculate_weighted_score(
        {"a": 50, "b": 50},
        {"a": 100, "b": 0},
    )

    assert result["score"] == 50
    assert result["coverage"] == 100


def test_missing_evidence():
    result = calculate_weighted_score(
        {"sql": 40, "python": 60},
        {"sql": None, "python": 90},
    )

    assert result["score"] is None
    assert result["coverage"] == 60


def test_all_evidence_missing():
    result = calculate_weighted_score(
        {"sql": 100},
        {"sql": None},
    )

    assert result["score"] is None
    assert result["coverage"] == 0


@pytest.mark.parametrize(
    "weights, scores",
    [
        ({"a": 90}, {"a": 80}),
        ({"a": -10, "b": 110}, {"a": 80, "b": 90}),
        ({"a": 100}, {"a": 101}),
        ({"a": 100}, {"a": -1}),
        ({"a": 100}, {}),
        ({"a": 100}, {"a": 80, "b": 90}),
        ({"a": 100}, {"a": True}),
        ({"a": 100}, {"a": float("nan")}),
    ],
)
def test_invalid_assessment(weights, scores):
    with pytest.raises(ValueError):
        calculate_weighted_score(weights, scores)

@pytest.fixture
def approved_framework():
    return CompetencyFramework.model_validate({
        "competencies": [
            {
                "name": "SQL",
                "description": "Database querying skills",
                "weight": 40,
            },
            {
                "name": "Python",
                "description": "Python programming skills",
                "weight": 60,
            },
        ]
    })


def test_framework_weighted_score(approved_framework):
    result = calculate_framework_score(
        approved_framework,
        {"SQL": 80, "Python": 90},
    )

    assert result["score"] == 86
    assert result["coverage"] == 100


def test_framework_missing_evidence(approved_framework):
    result = calculate_framework_score(
        approved_framework,
        {"SQL": None, "Python": 90},
    )

    assert result["score"] is None
    assert result["coverage"] == 60


def test_framework_rejects_unknown_competency(
    approved_framework
):
    with pytest.raises(ValueError):
        calculate_framework_score(
            approved_framework,
            {"SQL": 80, "Java": 90},
        )


def test_framework_rejects_omitted_competency(
    approved_framework
):
    with pytest.raises(ValueError):
        calculate_framework_score(
            approved_framework,
            {"SQL": 80},
        )