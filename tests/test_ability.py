"""Ability arithmetic: expected values are worked out by hand from the rules in ability.py."""

import pytest

from exerciseai import ability, corpus
from exerciseai.ability import Record, check_items, recommend, recommendations, resolve_exercise
from exerciseai.prescription import Item


def rec(signal, value, at="2026-01-01", exercise="push-up"):
    return Record(exercise, signal, value, at)


@pytest.mark.parametrize("signal, value, expected", [
    ("max_reps", 4, (5, 6)),      # "a little above" the maximum
    ("max_reps", 7, (8, 9)),
    ("too_easy", 6, (8, 10)),     # 6 was too easy -> about 8
    ("too_hard", 10, (7, 9)),
    ("too_hard", 5, (3, 4)),      # never below the easier band's floor of 3
    ("too_hard", 3, (3, 3)),
])
def test_rep_ranges(signal, value, expected):
    r = recommend("push-up", [rec(signal, value)])
    assert (r.low, r.high, r.kind) == expected + ("reps",)


def test_hold_ranges():
    def hold(*reports):
        return recommend("plank", list(reports))

    def seconds_then(signal, value):  # a verdict on a hold follows a report in seconds, so its unit is known
        return hold(Record("plank", "max_seconds", 10, "2025"), Record("plank", signal, value, "2026"))

    assert (hold(Record("plank", "max_seconds", 20)).low, hold(Record("plank", "max_seconds", 20)).high) == (25, 30)
    assert (seconds_then("too_easy", 30).low, seconds_then("too_easy", 30).high) == (40, 50)
    assert (seconds_then("too_hard", 40).low, seconds_then("too_hard", 40).high) == (25, 35)
    assert (seconds_then("too_hard", 20).low, seconds_then("too_hard", 20).high) == (15, 15)  # never below 15 s
    assert seconds_then("too_easy", 30).kind == "seconds"


def test_a_high_maximum_needs_no_cap():
    assert recommend("push-up", [rec("max_reps", 8)]) is None
    assert recommend("push-up", [rec("max_reps", 20)]) is None
    assert recommend("plank", [Record("plank", "max_seconds", 30)]) is None
    assert recommend("plank", [Record("plank", "max_seconds", 29)]).low == 34


def test_the_newest_report_decides_and_order_does_not_matter():
    reports = [rec("too_easy", 6, "2026-03-01"), rec("max_reps", 4, "2026-01-01")]
    assert (recommend("push-up", reports).low, recommend("push-up", reports).high) == (8, 10)
    assert recommend("push-up", [rec("max_reps", 4, "2026-01-01"), rec("max_reps", 10, "2026-03-01")]) is None
    assert recommend("push-up", [rec("max_reps", 10, "2026-01-01"), rec("max_reps", 4, "2026-03-01")]).high == 6


def test_reports_with_the_same_timestamp_keep_their_order():
    # the clock can tie (Windows is coarse); sorting is stable, so the report added last still wins
    tied = [rec("max_reps", 4, "same"), rec("too_easy", 6, "same")]
    assert (recommend("push-up", tied).low, recommend("push-up", tied).high) == (8, 10)
    reversed_order = [rec("too_easy", 6, "same"), rec("max_reps", 4, "same")]
    assert recommend("push-up", reversed_order).high == 6


def test_a_verdict_without_a_number_builds_on_the_range_before_it():
    harder = recommend("push-up", [rec("max_reps", 4, "1"), rec("too_easy", None, "2")])  # they did the top: 6
    assert (harder.low, harder.high) == (8, 10)
    easier = recommend("push-up", [rec("max_reps", 4, "1"), rec("too_hard", None, "2")])
    assert (easier.low, easier.high) == (3, 5)
    assert recommend("push-up", [rec("too_easy", None)]) is None  # nothing to build on
    assert recommend("push-up", [rec("max_reps", None), rec("max_reps", 0)]) is None


def test_other_exercises_and_empty_history_are_ignored():
    assert recommend("push-up", []) is None
    assert recommend("push-up", [rec("max_reps", 4, exercise="plank")]) is None
    found = recommendations([rec("max_reps", 4), rec("max_reps", 10, exercise="plank")])
    assert list(found) == ["push-up"]


def test_profile_test_results_are_the_oldest_reports():
    records = ability.records_from_test_results({"pushups": 4, "plank_seconds": 30, "mile_minutes": 9})
    assert {(r.exercise_id, r.signal, r.value) for r in records} == {("push-up", "max_reps", 4), ("plank", "max_seconds", 30)}
    assert all(r.at == "" for r in records)
    # a newer report from the message beats the profile
    newer = records + [rec("max_reps", 12, "2026-05-01")]
    assert "push-up" not in recommendations(newer)


def test_check_items_enforces_the_range_and_the_unit():
    r = {"push-up": recommend("push-up", [rec("max_reps", 4)])}  # 5-6 reps
    assert check_items([Item("push-up", "easier", 2, reps=5)], r) == []
    assert check_items([Item("push-up", "easier", 2, reps=6)], r) == []
    too_many = check_items([Item("push-up", "default", 2, reps=10)], r)
    assert len(too_many) == 1 and "outside 5-6" in too_many[0] and "you reported a maximum of 4" in too_many[0]
    assert "outside 5-6" in check_items([Item("push-up", "easier", 2, reps=4)], r)[0]  # a floor too, so it progresses
    assert "give it in reps" in check_items([Item("push-up", "default", 2, seconds=30)], r)[0]
    assert check_items([Item("plank", "default", 2, seconds=30)], r) == []  # no record for plank


def test_describe_tells_the_planner_the_range():
    text = ability.describe(recommend("push-up", [rec("max_reps", 4)]))
    assert "push-up: prescribe 5-6 reps" in text and "you reported a maximum of 4" in text


@pytest.mark.parametrize("words, expected", [
    ("push ups", "push-up"), ("Push-Up", "push-up"), ("pushup", "push-up"), ("push-ups", "push-up"),
    ("knee push-ups", "knee-push-ups"), ("plank", "plank"), ("  Plank  ", "plank"),
    ("quantum teleport", None), ("", None), ("---", None),
])
def test_exercise_names_resolve_to_one_id_or_none(words, expected):
    assert resolve_exercise(words, corpus.load_exercises()) == expected


def test_an_ambiguous_name_resolves_to_nothing():
    exercises = [{"id": "a-1", "name_en": "Side Plank"}, {"id": "b-2", "name_en": "Side-Plank"}]
    assert resolve_exercise("side plank", exercises) is None
