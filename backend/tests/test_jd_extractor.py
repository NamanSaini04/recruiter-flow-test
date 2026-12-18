from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from conftest import BACKEND, load_module


SAMPLE = {
    "must_have": ["Python", "FastAPI"],
    "nice_to_have": ["AWS"],
    "years_of_experience": ["3-5 years"],
    "industries": [],
    "certifications": [],
    "languages": [],
}


@pytest.fixture
def ai_service(monkeypatch):
    module = load_module(
        monkeypatch,
        "jd_extractor",
        BACKEND / "jd_extractor.py",
    )

    monkeypatch.setenv("OPENAI_API_KEY", "fake-test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")

    fake = MagicMock()
    monkeypatch.setattr(module, "OpenAI", fake)

    parser = (
        fake.return_value.__enter__
        .return_value.responses.parse
    )

    return module, fake, parser


def test_valid_ai_extraction(ai_service):
    module, fake, parser = ai_service

    parser.return_value = SimpleNamespace(
        status="completed",
        output_parsed=module.JDRequirements(**SAMPLE),
    )

    result = module.extract_requirements(
        "Python and FastAPI required. AWS preferred."
    )

    assert result.model_dump() == SAMPLE
    parser.assert_called_once()
    assert parser.call_args.kwargs["store"] is False
    assert parser.call_args.kwargs["model"] == "gpt-4o-mini"


def test_missing_api_key(ai_service, monkeypatch):
    module, fake, parser = ai_service
    monkeypatch.delenv("OPENAI_API_KEY")

    with pytest.raises(module.JDExtractionError):
        module.extract_requirements("Python Developer")

    fake.assert_not_called()


@pytest.mark.parametrize("text", [
    "",
    "x" * 10001,
])
def test_invalid_description(ai_service, text):
    module, fake, parser = ai_service

    with pytest.raises(module.JDExtractionError):
        module.extract_requirements(text)

    fake.assert_not_called()


@pytest.mark.parametrize("status", [
    "incomplete",
    "completed",
])
def test_missing_ai_output(ai_service, status):
    module, fake, parser = ai_service

    parser.return_value = SimpleNamespace(
        status=status,
        output_parsed=None,
    )

    with pytest.raises(module.JDExtractionError):
        module.extract_requirements("Python Developer")


def test_openai_failure(ai_service):
    module, fake, parser = ai_service

    parser.side_effect = module.OpenAIError(
        "Simulated provider failure"
    )

    with pytest.raises(module.JDExtractionError):
        module.extract_requirements("Python Developer")


@pytest.mark.parametrize("changes", [
    {"must_have": ["   "]},
    {"must_have": "Python"},
    {"unexpected": "Invalid field"},
    {"must_have": ["Python"] * 31},
])
def test_invalid_structured_data(ai_service, changes):
    module, fake, parser = ai_service

    data = {**SAMPLE, **changes}

    with pytest.raises(module.ValidationError):
        module.JDRequirements(**data)


def test_invalid_ai_response(ai_service):
    module, fake, parser = ai_service

    with pytest.raises(module.ValidationError) as caught:
        module.JDRequirements(must_have="Python")

    parser.side_effect = caught.value

    with pytest.raises(module.JDExtractionError):
        module.extract_requirements("Python Developer")