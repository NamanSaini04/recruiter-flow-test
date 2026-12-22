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