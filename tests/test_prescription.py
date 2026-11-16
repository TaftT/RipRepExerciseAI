"""Prescription tests with hand-computed expected values."""

import pytest

from exerciseai.prescription import (
    Item,
    calculate_calories,
    estimate_duration,
    plan_calories,
    validate_item,
    validate_plan,
)

PUSHUP = "push-up"  # dynamic, two-sided, MET 5.0
PLANK = "plank"  # static hold, MET 3.5
CRUNCH = "crunches"  # dynamic, MET 3.5
STEPUP = "balance-dome-step-up"  # dynamic, one-sided, MET 6.0


def pushups(**kw):
    return Item(PUSHUP, "default", sets=3, reps=10, tempo_s=4, rest_s=60, **kw)


def test_valid_default_item():
    assert validate_item(pushups()) == []


def test_reps_must_match_declared_level():
    assert validate_item(Item(PUSHUP, "easier", 2, reps=10)) != []
    assert validate_item(Item(PUSHUP, "easier", 2, reps=5)) == []
    assert validate_item(Item(PUSHUP, "harder", 2, reps=15)) == []


def test_holds_use_seconds_and_bands():
    assert validate_item(Item(PLANK, "default", 2, seconds=45)) == []
    assert validate_item(Item(PLANK, "default", 2, seconds=25)) != []  # that is an easier hold
    assert validate_item(Item(PLANK, "default", 2, reps=10)) != []  # holds cannot use reps
    assert validate_item(Item(PLANK, "default", 2, seconds=30, tempo_s=4)) != []


def test_timed_dynamic_set_is_allowed():
    assert validate_item(Item(CRUNCH, "default", 2, seconds=30, tempo_s=3)) == []


def test_exactly_one_of_reps_or_seconds():
    assert validate_item(Item(PUSHUP, "default", 2)) != []
    assert validate_item(Item(PUSHUP, "default", 2, reps=10, seconds=30)) != []


def test_limits_and_unknown_ids():
    assert validate_item(Item("not-an-exercise", "default", 2, reps=10)) != []
    assert validate_item(Item(PUSHUP, "default", 2, reps=10, tempo_s=2)) != []
    assert validate_item(Item(PUSHUP, "default", 2, reps=10, rest_s=5)) != []
    assert validate_item(Item(PUSHUP, "default", 2, reps=10, transition_s=120)) != []
    assert validate_plan([]) != []
    # only the last exercise's transition is ignored
    last_zero = [Item(PUSHUP, "default", 2, reps=10), Item(PLANK, "default", 2, seconds=45, transition_s=0)]
    assert validate_plan(last_zero) == []
    assert validate_plan(list(reversed(last_zero))) != []
    assert validate_item(last_zero[1]) != []  # the single-item check is unchanged
    # rest is only used between sets, so a one-set exercise may carry any rest value
    assert validate_item(Item(PUSHUP, "default", 1, reps=10, rest_s=0)) == []
    assert validate_item(Item(PUSHUP, "default", 2, reps=10, rest_s=0)) != []


def test_caps_rise_only_when_the_user_asks_for_harder():
    assert validate_item(Item(PUSHUP, "harder", 3, reps=25)) != []
    assert validate_item(Item(PUSHUP, "harder", 3, reps=25), asked_harder=True) == []
    assert validate_item(Item(PUSHUP, "harder", 4, reps=15)) != []
    assert validate_item(Item(PUSHUP, "harder", 4, reps=15), asked_harder=True) == []
    assert validate_item(Item(PUSHUP, "default", 3, reps=25), asked_harder=True) != []


def test_duration_single_exercise():
    # work 3 sets x 10 reps x 4 s = 120 s; rest 2 x 60 s = 120 s
    result = estimate_duration([pushups()])
    assert result["work_s"] == 120 and result["rest_s"] == 120 and result["transition_s"] == 0
    assert result["minutes"] == 4.0


def test_duration_two_exercises_with_transition():
    plank = Item(PLANK, "default", 2, seconds=30, rest_s=45)
    result = estimate_duration([pushups(transition_s=30), plank])
    # work 120 + 60; rest 120 + 45; one transition of 30 s (none after the last exercise)
    assert (result["work_s"], result["rest_s"], result["transition_s"]) == (180, 165, 30)
    assert result["minutes"] == 6.25


def test_duration_counts_both_sides_of_one_sided_exercise():
    item = Item(STEPUP, "default", 2, reps=10, tempo_s=3, rest_s=60)
    result = estimate_duration([item])
    # work 2 sets x 2 sides x 30 s = 120; rest 1 x 60 + 2 x 1 x 15 s side switch = 90
    assert result["work_s"] == 120 and result["rest_s"] == 90 and result["total_s"] == 210


def test_tempo_override_changes_only_rep_based_items():
    assert estimate_duration([pushups()], tempo_override=3)["total_s"] == 90 + 120
    assert estimate_duration([pushups()], tempo_override=5)["total_s"] == 150 + 120
    held = Item(PLANK, "default", 2, seconds=30, rest_s=45)
    assert estimate_duration([held], tempo_override=5)["total_s"] == estimate_duration([held])["total_s"]


def test_timed_dynamic_set_uses_its_seconds():
    item = Item(CRUNCH, "default", 2, seconds=30, tempo_s=3, rest_s=60)
    assert estimate_duration([item])["total_s"] == 60 + 60


def test_calories():
    assert calculate_calories(6.0, 70, 20) == 140.0  # 6 x 70 x (20/60)
    assert plan_calories([pushups()], 70) == pytest.approx(5.0 * 70 * 120 / 3600)  # active time only
    with pytest.raises(ValueError):
        calculate_calories(0, 70, 20)
