from copy import deepcopy
from decimal import Decimal
from itertools import permutations

import pytest

from backend.stage_scoring import STAGES, calculate_stage_scores


WEIGHTS = {"cv": 30, "questionnaire": 10, "psychometric": 25, "interview": 35}
EMPTY = dict.fromkeys(STAGES)


def test_missing_stages_are_excluded_from_weighted_average():
    scores = {"cv": 80, "questionnaire": 60, "psychometric": None, "interview": None}
    result = calculate_stage_scores(WEIGHTS, scores)
    assert result["original_overall"] == 75
    assert result["adjusted_overall"] == 75
    assert result["completed_stages"] == 2
    assert result["total_stages"] == 4
    assert result["completed_weight"] == 40
    assert [item["complete"] for item in result["stages"]] == [True, True, False, False]
    assert result["stages"][2]["original_score"] is None


def test_full_score_uses_each_configured_weight():
    scores = {"cv": 80, "questionnaire": 60, "psychometric": 50, "interview": 70}
    result = calculate_stage_scores(WEIGHTS, scores)
    assert result["original_overall"] == 67
    assert result["completed_weight"] == 100
    assert result["completed_stages"] == 4


def test_override_keeps_original_and_adjusted_results_distinct_without_mutation():
    scores = {"cv": 80, "questionnaire": 60, "psychometric": None, "interview": None}
    overrides = {"cv": 40}
    before = deepcopy((WEIGHTS, scores, overrides))
    result = calculate_stage_scores(WEIGHTS, scores, overrides)
    assert result["original_overall"] == 75
    assert result["adjusted_overall"] == 45
    assert result["stages"][0]["original_score"] == 80
    assert result["stages"][0]["adjusted_score"] == 40
    assert result["stages"][0]["overridden"] is True
    assert result["stages"][1]["overridden"] is False
    assert (WEIGHTS, scores, overrides) == before


def test_no_completed_or_zero_weight_only_never_produces_a_score():
    result = calculate_stage_scores(WEIGHTS, EMPTY)
    assert result["original_overall"] is None
    assert result["adjusted_overall"] is None
    assert result["completed_stages"] == 0
    assert result["completed_weight"] == 0

    zero_weight = {"cv": 0, "questionnaire": 0, "psychometric": 0, "interview": 100}
    result = calculate_stage_scores(zero_weight, {**EMPTY, "cv": 0})
    assert result["completed_stages"] == 1
    assert result["stages"][0]["complete"] is True
    assert result["original_overall"] is None
    assert result["adjusted_overall"] is None


def test_zero_is_a_completed_score_and_half_up_rounding_is_deterministic():
    weights = {"cv": 50, "questionnaire": 50, "psychometric": 0, "interview": 0}
    scores = {"cv": Decimal("2.34"), "questionnaire": Decimal("2.35"), "psychometric": 0, "interview": None}
    result = calculate_stage_scores(weights, scores)
    assert result["original_overall"] == 2.35
    assert result["completed_stages"] == 3
    assert result["stages"][2]["complete"] is True


def test_result_is_independent_of_input_dictionary_order_for_ties():
    scores = {"cv": 20, "questionnaire": 50, "psychometric": 60, "interview": 80}
    baseline = calculate_stage_scores(WEIGHTS, scores)
    for order in permutations(STAGES):
        assert calculate_stage_scores({key: WEIGHTS[key] for key in order}, {key: scores[key] for key in order}) == baseline
    assert calculate_stage_scores(WEIGHTS, scores)["original_overall"] == baseline["original_overall"]


def test_equal_overalls_remain_equal_without_a_tie_break_or_ranking():
    first = calculate_stage_scores(WEIGHTS, {**EMPTY, "cv": 80, "questionnaire": 60})
    second = calculate_stage_scores(WEIGHTS, {**EMPTY, "cv": 70, "questionnaire": 90})
    assert first["original_overall"] == second["original_overall"] == 75
    assert first["stages"] != second["stages"]
    assert "rank" not in first and "rank" not in second


def test_exact_weight_sum_and_original_values_are_not_rounded_by_decimal_context():
    nearly_100 = {**WEIGHTS, "interview": Decimal("34." + "9" * 35)}
    with pytest.raises(ValueError):
        calculate_stage_scores(nearly_100, EMPTY)
    exact = Decimal("80.123456789123456789123456789")
    result = calculate_stage_scores(WEIGHTS, {**EMPTY, "cv": exact})
    assert result["original_overall"] == 80.12
    assert result["stages"][0]["original_score"] == exact


def test_pathological_precision_is_bounded_before_exact_arithmetic():
    with pytest.raises(ValueError, match="precision"):
        calculate_stage_scores(WEIGHTS, {**EMPTY, "cv": Decimal("1e-257")})
    with pytest.raises(ValueError, match="precision"):
        calculate_stage_scores(WEIGHTS, {**EMPTY, "cv": Decimal("0e-257")})
    with pytest.raises(ValueError, match="precision"):
        calculate_stage_scores({**WEIGHTS, "questionnaire": Decimal("0e+257")}, EMPTY)


@pytest.mark.parametrize("weights", [
    {}, {"cv": 100}, {**WEIGHTS, "unknown": 0}, {**WEIGHTS, "cv": -1},
    {**WEIGHTS, "cv": 101}, {**WEIGHTS, "cv": True}, {**WEIGHTS, "cv": float("nan")},
    {**WEIGHTS, "cv": float("inf")}, {**WEIGHTS, "cv": 29},
])
def test_invalid_weights_are_rejected(weights):
    with pytest.raises(ValueError):
        calculate_stage_scores(weights, EMPTY)


@pytest.mark.parametrize("scores", [
    {}, {"cv": None}, {**EMPTY, "unknown": 1}, {**EMPTY, "cv": -1},
    {**EMPTY, "cv": 101}, {**EMPTY, "cv": False}, {**EMPTY, "cv": float("nan")},
    {**EMPTY, "cv": float("inf")}, {**EMPTY, "cv": "80"},
])
def test_invalid_scores_are_rejected(scores):
    with pytest.raises(ValueError):
        calculate_stage_scores(WEIGHTS, scores)


@pytest.mark.parametrize("overrides", [
    [], {"unknown": 10}, {"cv": 10}, {"interview": None},
    {"interview": True}, {"interview": -1}, {"interview": 101},
])
def test_invalid_or_missing_stage_overrides_are_rejected(overrides):
    with pytest.raises(ValueError):
        calculate_stage_scores(WEIGHTS, {**EMPTY, "interview": 80}, overrides)
