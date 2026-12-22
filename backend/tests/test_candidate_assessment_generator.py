import json
import sys

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from openai import OpenAIError

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

import candidate_assessment_generator as generator

from candidate_applications import CandidateAnswer
from candidate_assessment_result import CandidateAssessmentResult
from competency_framework import CompetencyFramework
from screening_questionnaire import ScreeningQuestionnaire


@pytest.fixture
def ctx(monkeypatch):

    monkeypatch.setenv(
        "CANDIDATE_ASSESSMENT_AI_ENABLED", "true"
    )
    monkeypatch.setenv(
        "OPENAI_API_KEY", "synthetic-test-key"
    )
    monkeypatch.setenv(
        "OPENAI_MODEL", "synthetic-test-model"
    )

    framework = CompetencyFramework(
        competencies=[
            {
                "name": "Python",
                "description": "Analyse business data.",
                "weight": 100,
            }
        ]
    )

    questionnaire = ScreeningQuestionnaire(
        questions=[
            {
                "competency_name": "Python",
                "question": "Describe a Python project.",
                "evaluation_guidance": "Look for data cleaning.",
            }
        ]
    )

    answers = [
        CandidateAnswer(
            question_id=1,
            answer="Cleaned sales data using Pandas.",
        )
    ]

    assessment = CandidateAssessmentResult(
        competencies=[
            {
                "competency_name": "Python",
                "score": 80,
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 1,
                        "quote": "Cleaned sales data using Pandas.",
                    }
                ],
                "rationale": "Relevant data cleaning experience.",
                "missing_evidence": [],
            }
        ]
    )

    calls = []

    state = {
        "status": "completed",
        "result": assessment,
        "error": False,
    }

    def fake_parse(**kwargs):
        calls.append(kwargs)

        if state["error"]:
            raise OpenAIError("Private provider error.")

        return SimpleNamespace(
            status=state["status"],
            output_parsed=state["result"],
        )

    @contextmanager
    def fake_openai(**kwargs):
        yield SimpleNamespace(
            responses=SimpleNamespace(
                parse=fake_parse
            )
        )

    monkeypatch.setattr(
        generator, "OpenAI", fake_openai
    )

    return SimpleNamespace(
        inputs={
            "framework": framework,
            "questionnaire": questionnaire,
            "answers": answers,
            "cv_text": "Python and Pandas experience.",
        },
        calls=calls,
        state=state,
    )


def run_assessment(ctx):
    return generator.generate_candidate_assessment(
        **ctx.inputs
    )


def test_successful_assessment(ctx):

    result = run_assessment(ctx)

    assert result.competencies[0].score == 80
    assert len(ctx.calls) == 1

    request = ctx.calls[0]

    assert request["store"] is False
    assert request["model"] == "synthetic-test-model"
    assert request["text_format"] is CandidateAssessmentResult

    payload = json.loads(
        request["input"][1]["content"]
    )

    assert set(payload) == {
        "competencies",
        "screening_evidence",
        "cv_text",
    }

    assert "weight" not in payload["competencies"][0]


def test_insufficient_evidence(ctx):

    item = ctx.state["result"].competencies[0]

    item.score = None
    item.evidence = []
    item.rationale = "Insufficient supporting evidence."
    item.missing_evidence = [
        "Provide a specific project example."
    ]

    assert run_assessment(ctx).competencies[0].score is None


@pytest.mark.parametrize(
    "flag", [None, "false", "TRUE"]
)
def test_disabled_assessment(ctx, monkeypatch, flag):

    if flag is None:
        monkeypatch.delenv(
            "CANDIDATE_ASSESSMENT_AI_ENABLED",
            raising=False,
        )
    else:
        monkeypatch.setenv(
            "CANDIDATE_ASSESSMENT_AI_ENABLED",
            flag,
        )

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)

    assert ctx.calls == []


@pytest.mark.parametrize(
    "variable", ["OPENAI_API_KEY", "OPENAI_MODEL"]
)
def test_missing_configuration(ctx, monkeypatch, variable):

    monkeypatch.delenv(variable, raising=False)

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)

    assert ctx.calls == []


@pytest.mark.parametrize(
    "cv_text", [123, "   ", "x" * 10001]
)
def test_invalid_cv_text(ctx, cv_text):

    ctx.inputs["cv_text"] = cv_text

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)

    assert ctx.calls == []


@pytest.mark.parametrize(
    "status,has_result",
    [
        ("incomplete", True),
        ("completed", False),
    ],
)
def test_incomplete_response(ctx, status, has_result):

    ctx.state["status"] = status

    if not has_result:
        ctx.state["result"] = None

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)


def test_fabricated_evidence(ctx):

    ctx.state["result"].competencies[0].evidence[0].quote = (
        "Managed a global analytics department."
    )

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)


def test_unknown_competency(ctx):

    ctx.state["result"].competencies[0].competency_name = (
        "Excel"
    )

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)


def test_provider_error(ctx):

    ctx.state["error"] = True

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ) as error:
        run_assessment(ctx)

    assert "Private provider error" not in str(error.value)


def test_invalid_screening_answers(ctx):

    ctx.inputs["answers"] = []

    with pytest.raises(
        generator.CandidateAssessmentGenerationError
    ):
        run_assessment(ctx)

    assert ctx.calls == []