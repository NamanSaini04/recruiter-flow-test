from decimal import Decimal, ROUND_HALF_UP


def validate_number(value):
    if isinstance(value, bool) or not isinstance(
        value, (int, float, Decimal)
    ):
        raise ValueError("Expected a numeric value.")

    number = Decimal(str(value))

    if not number.is_finite():
        raise ValueError("Value must be finite.")

    if number < 0 or number > 100:
        raise ValueError("Value must be between 0 and 100.")

    return number


def calculate_weighted_score(weights, scores):
    if not isinstance(weights, dict) or not isinstance(
        scores, dict
    ):
        raise ValueError("Weights and scores must be dictionaries.")

    if not weights or weights.keys() != scores.keys():
        raise ValueError("Competency identifiers must match.")

    if any(
        not isinstance(key, str) or not key.strip()
        for key in weights
    ):
        raise ValueError("Invalid competency identifier.")

    normalized_weights = {
        key: validate_number(value)
        for key, value in weights.items()
    }

    if sum(normalized_weights.values()) != Decimal("100"):
        raise ValueError("Weights must total 100.")

    weighted_score = Decimal("0")
    coverage = Decimal("0")
    complete = True

    for competency, weight in normalized_weights.items():
        raw_score = scores[competency]

        if raw_score is None:
            if weight > 0:
                complete = False
            continue

        score = validate_number(raw_score)

        weighted_score += weight * score / Decimal("100")
        coverage += weight

    final_score = None

    if complete:
        final_score = float(
            weighted_score.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
        )

    return {
        "score": final_score,
        "coverage": float(coverage),
    }

def calculate_framework_score(framework, scores):
    """Calculate a score using a validated competency framework."""

    weights = {
        competency.name: competency.weight
        for competency in framework.competencies
    }

    return calculate_weighted_score(weights, scores)


def build_screening_evidence(framework, questionnaire, answers):
    """Map candidate screening answers to approved competencies."""

    from candidate_applications import CandidateAnswer
    from screening_questionnaire import (
        validate_questionnaire_for_framework,
    )

    validate_questionnaire_for_framework(
        questionnaire,
        framework,
    )

    if not isinstance(answers, list):
        raise ValueError("Answers must be a list.")

    if any(
        not isinstance(answer, CandidateAnswer)
        for answer in answers
    ):
        raise ValueError("Answers must be validated.")

    validated_answers = [
        CandidateAnswer.model_validate(answer.model_dump())
        for answer in answers
    ]

    expected_ids = list(
        range(1, len(questionnaire.questions) + 1)
    )

    actual_ids = [
        answer.question_id
        for answer in validated_answers
    ]

    if actual_ids != expected_ids:
        raise ValueError(
            "Answers must match the screening question sequence."
        )

    evidence = {
        competency.name: []
        for competency in framework.competencies
    }

    for question, answer in zip(
        questionnaire.questions,
        validated_answers,
        strict=True,
    ):
        evidence[question.competency_name].append(
            {
                "question_id": answer.question_id,
                "question": question.question,
                "evaluation_guidance": question.evaluation_guidance,
                "answer": answer.answer,
            }
        )

    return evidence