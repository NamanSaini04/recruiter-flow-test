import importlib
import json

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError


@pytest.fixture
def ai_service(monkeypatch):

    backend = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(backend))

    module = importlib.import_module(
        "competency_generator"
    )

    monkeypatch.setenv(
        "OPENAI_API_KEY", "test-only-key"
    )

    monkeypatch.setenv(
        "OPENAI_MODEL", "test-model"
    )

    factory = MagicMock()
    client = factory.return_value.__enter__.return_value

    monkeypatch.setattr(
        module, "OpenAI", factory
    )

    return module, factory, client.responses.parse


def make_input(module):
    return module.CompetencyGenerationInput(
        title="AI Engineer",
        job_description=(
            "Python, SQL and machine learning skills required."
        ),
        hiring_manager_notes=(
            "Experience deploying ML models is preferred."
        ),
        jd_requirements={
            "must_have": ["Python", "SQL"],
            "nice_to_have": ["Model deployment"],
            "years_of_experience": [],
            "industries": [],
            "certifications": [],
            "languages": [],
        },
    )


def make_suggestions(count=6):
    return {
        "competencies": [
            {
                "name": f"Skill {i + 1}",
                "description": f"Assess job-relevant skill {i + 1}",
            }
            for i in range(count)
        ]
    }


def test_successful_generation(ai_service):
    module, factory, parser = ai_service

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed=module.CompetencySuggestions(
            **make_suggestions()
        ),
    )

    framework = module.generate_competencies(
        make_input(module)
    )

    assert len(framework.competencies) == 6

    weights = [
        item.weight
        for item in framework.competencies
    ]

    assert weights == [17, 17, 17, 17, 16, 16]
    assert sum(weights) == 100

    factory.assert_called_once_with(
        api_key="test-only-key",
        timeout=30,
        max_retries=0,
    )

    options = parser.call_args.kwargs

    assert options["model"] == "test-model"
    assert options["store"] is False
    assert options["text_format"] is module.CompetencySuggestions

    payload = json.loads(
        options["input"][1]["content"]
    )

    assert payload["title"] == "AI Engineer"
    assert payload["jd_requirements"]["must_have"] == [
        "Python", "SQL"
    ]

    assert "hiring_manager_notes" in payload


def test_default_model(ai_service, monkeypatch):
    module, factory, parser = ai_service

    monkeypatch.delenv(
        "OPENAI_MODEL", raising=False
    )

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed=make_suggestions(),
    )

    module.generate_competencies(
        make_input(module)
    )

    assert parser.call_args.kwargs["model"] == "gpt-6-luna"


def test_sparse_job_description(ai_service):
    module, factory, parser = ai_service

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed=make_suggestions(1),
    )

    result = module.generate_competencies(
        make_input(module)
    )

    assert len(result.competencies) == 1
    assert result.competencies[0].weight == 100


@pytest.mark.parametrize(
    "status,parsed",
    [
        ("incomplete", make_suggestions()),
        ("completed", None),
    ],
)
def test_incomplete_response(
    ai_service, status, parsed
):
    module, factory, parser = ai_service

    parser.return_value = SimpleNamespace(
        status=status,
        output_parsed=parsed,
    )

    with pytest.raises(
        module.CompetencyGenerationError,
        match="did not complete",
    ):
        module.generate_competencies(
            make_input(module)
        )


def test_missing_api_key(
    ai_service, monkeypatch
):
    module, factory, parser = ai_service

    monkeypatch.delenv(
        "OPENAI_API_KEY", raising=False
    )

    with pytest.raises(
        module.CompetencyGenerationError,
        match="not configured",
    ):
        module.generate_competencies(
            make_input(module)
        )

    factory.assert_not_called()


def test_empty_suggestions(ai_service):
    module, factory, parser = ai_service

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed={"competencies": []},
    )

    with pytest.raises(
        module.CompetencyGenerationError,
        match="Insufficient information",
    ):
        module.generate_competencies(
            make_input(module)
        )


@pytest.mark.parametrize("payload", [
    {
        "competencies": [
            {"name": "Python", "description": "Skill"},
            {"name": "python", "description": "Duplicate"},
        ]
    },
    make_suggestions(8),
    {"competencies": [{"name": "Python"}]},
    {
        "competencies": [
            {
                "name": "Python",
                "description": "Programming",
                "weight": 100,
            }
        ]
    },
])
def test_invalid_ai_response(
    ai_service, payload
):
    module, factory, parser = ai_service

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed=payload,
    )

    with pytest.raises(
        module.CompetencyGenerationError,
        match="generation failed",
    ):
        module.generate_competencies(
            make_input(module)
        )


def test_provider_failure(ai_service):
    module, factory, parser = ai_service

    parser.side_effect = module.OpenAIError(
        "Provider unavailable"
    )

    with pytest.raises(
        module.CompetencyGenerationError,
        match="generation failed",
    ):
        module.generate_competencies(
            make_input(module)
        )


@pytest.mark.parametrize("changes", [
    {"title": ""},
    {"job_description": "   "},
    {"hiring_manager_notes": "A" * 5001},
    {"unexpected_field": "invalid"},
])
def test_invalid_generation_input(
    ai_service, changes
):
    module, factory, parser = ai_service

    payload = make_input(module).model_dump()
    payload.update(changes)

    with pytest.raises(ValidationError):
        module.CompetencyGenerationInput(
            **payload
        )

    factory.assert_not_called()