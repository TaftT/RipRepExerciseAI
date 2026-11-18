"""What a user can do, per exercise, worked out from their reports. Pure arithmetic: no model, no files.

A report is a record: a maximum ("I managed 4 push-ups"), or a verdict on a prescription ("6 was too easy").
The newest report decides the next prescription range; a report without a number builds on the range before it.
The numbers are our starting guesses (docs/SOURCES.md section 5) and are meant to be tuned from feedback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Signal = Literal["max_reps", "max_seconds", "too_easy", "too_hard"]
SIGNALS = ("max_reps", "max_seconds", "too_easy", "too_hard")

REPS_NORMAL_FROM = 8  # the CDC default band starts here; a maximum at or above it needs no cap
HOLD_NORMAL_FROM = 30  # the default hold band starts here
REPS_FLOOR, HOLD_FLOOR = 3, 15  # the lowest values of the easier bands

# profile test_results keys -> (exercise id, signal)
TEST_RESULT_KEYS = {"pushups": ("push-up", "max_reps"), "plank_seconds": ("plank", "max_seconds")}


@dataclass(frozen=True)
class Record:
    exercise_id: str
    signal: Signal
    value: float | None = None  # reps or seconds the user did, or their maximum
    at: str = ""  # ISO timestamp; records are applied oldest first


@dataclass(frozen=True)
class Recommendation:
    exercise_id: str
    kind: Literal["reps", "seconds"]
    low: int
    high: int
    basis: str  # what this range comes from, shown to the planner and the user

    def allows(self, value: float) -> bool:
        return self.low <= value <= self.high


def _range(kind: str, signal: str, value: float) -> tuple[int, int]:
    v = round(value)
    if kind == "reps":
        return {
            "max_reps": (v + 1, v + 2),
            "too_easy": (v + 2, v + 4),
            "too_hard": (max(REPS_FLOOR, v - 3), max(REPS_FLOOR, v - 1)),
        }[signal]
    return {
        "max_seconds": (v + 5, v + 10),
        "too_easy": (v + 10, v + 20),
        "too_hard": (max(HOLD_FLOOR, v - 15), max(HOLD_FLOOR, v - 5)),
    }[signal]


def recommend(exercise_id: str, records: list[Record]) -> Recommendation | None:
    """The range to prescribe for one exercise, or None when no cap applies (no reports, or a high maximum)."""
    current: Recommendation | None = None
    for record in sorted((r for r in records if r.exercise_id == exercise_id), key=lambda r: r.at):
        kind = "seconds" if record.signal == "max_seconds" else "reps" if record.signal == "max_reps" else (
            current.kind if current else None)
        value = record.value
        if record.signal in ("too_easy", "too_hard"):
            if value is None and current is not None:
                value = current.high  # "that was too easy" with no number: they did the top of what we prescribed
            if kind is None:
                kind = "reps"  # a first verdict with a number is read as repetitions
            if value is None:
                continue  # nothing to build on and no number: the report cannot be used
        if value is None or value <= 0:
            continue
        if record.signal in ("max_reps", "max_seconds"):
            normal_from = REPS_NORMAL_FROM if kind == "reps" else HOLD_NORMAL_FROM
            if value >= normal_from:
                current = None  # strong enough for the normal bands
                continue
        low, high = _range(kind, record.signal, value)
        unit = "reps" if kind == "reps" else "s"
        what = {"max_reps": f"you reported a maximum of {value:g}", "max_seconds": f"you reported holding {value:g} s",
                "too_easy": f"{value:g} {unit} was too easy", "too_hard": f"{value:g} {unit} was too hard"}[record.signal]
        current = Recommendation(exercise_id, kind, low, high, what)
    return current


def recommendations(records: list[Record]) -> dict[str, Recommendation]:
    found = {}
    for exercise_id in sorted({r.exercise_id for r in records}):
        recommendation = recommend(exercise_id, records)
        if recommendation:
            found[exercise_id] = recommendation
    return found


def records_from_test_results(test_results: dict[str, float]) -> list[Record]:
    """The profile's test results are the oldest reports (timestamp empty sorts first)."""
    return [Record(TEST_RESULT_KEYS[key][0], TEST_RESULT_KEYS[key][1], value, "")
            for key, value in test_results.items() if key in TEST_RESULT_KEYS]


def check_items(items, recommendations_by_id: dict[str, Recommendation]) -> list[str]:
    """Errors for plan items whose reps or seconds fall outside what the user can do. `items` are prescription.Items."""
    errors = []
    for item in items:
        recommendation = recommendations_by_id.get(item.exercise_id)
        if recommendation is None:
            continue
        value = item.reps if recommendation.kind == "reps" else item.seconds
        if value is None:
            errors.append(f"{item.exercise_id}: this user reports {recommendation.basis}, so give it in {recommendation.kind}")
        elif not recommendation.allows(value):
            errors.append(
                f"{item.exercise_id}: {value} {recommendation.kind} is outside {recommendation.low}-{recommendation.high} "
                f"for this user ({recommendation.basis})"
            )
    return errors


BANDS = {
    "reps": {"easier": (3, 7), "default": (8, 12), "harder": (13, 20)},
    "seconds": {"easier": (15, 29), "default": (30, 49), "harder": (50, 90)},
}


def level_hint(recommendation: Recommendation) -> str:
    """The level whose band contains the whole range, so the planner does not pick a level that rejects its numbers."""
    for level, (low, high) in BANDS[recommendation.kind].items():
        if low <= recommendation.low and recommendation.high <= high:
            return f"use level {level}"
    return "pick one value inside a single level's band (easier, default or harder), and set that level"


def describe(recommendation: Recommendation) -> str:
    unit = "reps" if recommendation.kind == "reps" else "seconds"
    return (f"{recommendation.exercise_id}: prescribe {recommendation.low}-{recommendation.high} {unit} per set "
            f"({recommendation.basis}); {level_hint(recommendation)}")


_SQUASH = re.compile(r"[^a-z0-9]")


def squash(name: str) -> str:
    """'Push-Ups', 'push ups' and 'pushup' all become 'pushup'."""
    return _SQUASH.sub("", name.lower()).removesuffix("s")


def resolve_exercise(name: str, exercises: list[dict]) -> str | None:
    """The exercise id for a name the user typed, or None when it matches no exercise or more than one."""
    key = squash(name)
    if not key:
        return None
    matches = {e["id"] for e in exercises if key in (squash(e["name_en"]), squash(e["id"]))}
    return matches.pop() if len(matches) == 1 else None
