"""Pure four-stage scoring arithmetic; no stage derivation or persistence.

This foundation does not interpret assessment records or determine whether a
stage is valid evidence. Callers must establish that separately before using
the result. It is not connected to an API, ranking, or hiring decision.
"""

from fractions import Fraction

if __package__:
    from .candidate_assessment import validate_number
else:
    from candidate_assessment import validate_number


STAGES = ("cv", "questionnaire", "psychometric", "interview")
_MAX_DECIMAL_DIGITS = 256


def _number(value):
    number = validate_number(value)
    # Bound work on adversarially precise Decimals before exact arithmetic.
    # This is a technical prototype limit, not a business scoring policy.
    if (len(number.as_tuple().digits) > _MAX_DECIMAL_DIGITS
            or abs(number.as_tuple().exponent) > _MAX_DECIMAL_DIGITS):
        raise ValueError("Number has unsupported precision.")
    return number


def validate_stage_weights(weights):
    """Return validated Decimals with an exact 100% total."""
    if not isinstance(weights, dict) or set(weights) != set(STAGES):
        raise ValueError("Weights must identify all four stages.")
    validated = {stage: _number(weights[stage]) for stage in STAGES}
    if sum((Fraction(value) for value in validated.values()), Fraction(0)) != 100:
        raise ValueError("Stage weights must total 100.")
    return validated


def calculate_stage_scores(weights, original_scores, overrides=None):
    """Normalize explicitly supplied completed stages to an overall score.

    Both dictionaries must identify all four stages; ``None`` means no score
    was supplied. An optional override replaces only an existing stage score
    in the adjusted calculation and never changes the original. Here original
    means the supplied baseline, with no assertion that it is AI-generated.
    The arithmetic rounds the overall values to two decimal places half-up, as a
    technical display rule. A zero weighted completed set has no overall.

    The caller supplies the configuration and is responsible for its version,
    provenance, authorization, audit, and evidence. No candidate source is
    converted to a stage here, and no tier or recommendation is inferred.
    """
    validated_weights = validate_stage_weights(weights)
    if not isinstance(original_scores, dict) or set(original_scores) != set(STAGES):
        raise ValueError("Scores must identify all four stages.")
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict) or not set(overrides).issubset(STAGES):
        raise ValueError("Overrides must identify known stages.")

    original = {
        stage: None if original_scores[stage] is None else _number(original_scores[stage])
        for stage in STAGES
    }
    adjusted = original.copy()
    for stage, score in overrides.items():
        if original[stage] is None:
            raise ValueError("An unavailable stage cannot be overridden.")
        adjusted[stage] = _number(score)

    completed = [stage for stage in STAGES if original[stage] is not None]
    completed_weight = sum((Fraction(validated_weights[stage]) for stage in completed), Fraction(0))

    def overall(scores):
        if completed_weight == 0:
            return None
        weighted_sum = sum(
            (Fraction(validated_weights[stage]) * Fraction(scores[stage]) for stage in completed),
            Fraction(0),
        )
        score = weighted_sum / completed_weight
        cents = (200 * score.numerator + score.denominator) // (2 * score.denominator)
        return cents / 100

    return {
        "original_overall": overall(original),
        "adjusted_overall": overall(adjusted),
        "completed_stages": len(completed),
        "total_stages": len(STAGES),
        "completed_weight": float(completed_weight),
        "stages": [
            {
                "stage": stage,
                "weight": weights[stage],
                "complete": original[stage] is not None,
                "original_score": original_scores[stage],
                "adjusted_score": overrides[stage] if stage in overrides else original_scores[stage],
                "overridden": stage in overrides,
            }
            for stage in STAGES
        ],
    }
