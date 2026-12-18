import pytest
from pydantic import ValidationError

from backend.competency_framework import allocate_equal_weights

from backend.competency_framework import (
    Competency,
    CompetencyFramework,
)


def make_competency(name, weight):
    return {
        "name": name,
        "description": "Relevant job competency",
        "weight": weight,
    }


def test_valid_framework():
    framework = CompetencyFramework(
        competencies=[
            make_competency(" Python ", 40),
            make_competency("Machine Learning", 35),
            make_competency("SQL", 25),
        ]
    )

    assert len(framework.competencies) == 3
    assert framework.competencies[0].name == "Python"

    assert sum(
        item.weight for item in framework.competencies
    ) == 100


@pytest.mark.parametrize("weights", [
    [100],
    [10] * 10,
])
def test_valid_competency_count(weights):
    framework = CompetencyFramework(
        competencies=[
            make_competency(f"Skill {i}", weight)
            for i, weight in enumerate(weights)
        ]
    )

    assert len(framework.competencies) == len(weights)


@pytest.mark.parametrize("weights", [
    [40, 35, 20],
    [40, 35, 30],
])
def test_invalid_total_weight(weights):
    with pytest.raises(
        ValidationError,
        match="Total competency weight must equal 100",
    ):
        CompetencyFramework(
            competencies=[
                make_competency(f"Skill {i}", weight)
                for i, weight in enumerate(weights)
            ]
        )


@pytest.mark.parametrize("weight", [
    0,
    -1,
    101,
    40.5,
    "40",
    True,
])
def test_invalid_individual_weight(weight):
    with pytest.raises(ValidationError):
        Competency(
            **make_competency("Python", weight)
        )


@pytest.mark.parametrize("names", [
    ["Python", "python"],
    ["Machine Learning", "Machine   Learning"],
])
def test_duplicate_competencies(names):
    with pytest.raises(
        ValidationError,
        match="Competency names must be unique",
    ):
        CompetencyFramework(
            competencies=[
                make_competency(names[0], 50),
                make_competency(names[1], 50),
            ]
        )


@pytest.mark.parametrize("field,value", [
    ("name", "   "),
    ("description", ""),
    ("name", "A" * 121),
    ("description", "A" * 501),
])
def test_invalid_text(field, value):
    data = make_competency("Python", 100)
    data[field] = value

    with pytest.raises(ValidationError):
        Competency(**data)


def test_unexpected_field():
    with pytest.raises(ValidationError):
        Competency(
            name="Python",
            description="Programming skills",
            weight=100,
            unexpected_field="invalid",
        )


@pytest.mark.parametrize("count", [0, 11])
def test_invalid_competency_count(count):
    with pytest.raises(ValidationError):
        CompetencyFramework(
            competencies=[
                make_competency(f"Skill {i}", 1)
                for i in range(count)
            ]
        )

@pytest.mark.parametrize("count,expected", [
    (1, [100]),
    (2, [50, 50]),
    (3, [34, 33, 33]),
    (4, [25] * 4),
    (5, [20] * 5),
    (6, [17] * 4 + [16] * 2),
    (7, [15] * 2 + [14] * 5),
    (8, [13] * 4 + [12] * 4),
    (9, [12] + [11] * 8),
    (10, [10] * 10),
])
def test_allocate_equal_weights(count, expected):
    weights = allocate_equal_weights(count)

    assert weights == expected
    assert len(weights) == count
    assert sum(weights) == 100
    assert max(weights) - min(weights) <= 1


@pytest.mark.parametrize("count", [
    0, -1, 11, 1.5, "5", True
])
def test_invalid_weight_allocation_count(count):
    with pytest.raises(ValueError):
        allocate_equal_weights(count)