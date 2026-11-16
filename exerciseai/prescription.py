"""Prescription limits, duration, and calorie math.

The model chooses the level, reps or seconds, tempo, and rests for each exercise.
Code checks the numbers against fixed bands and does all the arithmetic.
Only the default repetition band (8-12) comes from a source (CDC); every other
number here is a project assumption and is documented in docs/SOURCES.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from . import corpus

LEVELS = ("easier", "default", "harder")
SECTIONS = ("warmup", "main", "cooldown")
REP_BANDS = {"easier": (3, 7), "default": (8, 12), "harder": (13, 20)}
HOLD_BANDS = {"easier": (15, 29), "default": (30, 49), "harder": (50, 90)}  # seconds
TEMPO_RANGE = (3.0, 5.0)  # seconds per repetition
SETS_RANGE = (1, 3)
REST_RANGE = (15, 90)  # seconds between sets
TRANSITION_RANGE = (15, 60)  # seconds between exercises
DEFAULT_TEMPO_S = 4.0
SWITCH_S = 15  # seconds to switch sides on a one-sided exercise
# Raised caps when the user explicitly asks for something harder.
HARDER_CAPS = {"reps": 30, "seconds": 120, "sets": 4}


@dataclass(frozen=True)
class Item:
    exercise_id: str
    level: str
    sets: int
    reps: int | None = None  # repetitions per set, or
    seconds: int | None = None  # seconds per set (a hold, or a timed set)
    tempo_s: float | None = None  # seconds per repetition; not used for holds
    rest_s: int = 60
    transition_s: int = 30  # pause after this exercise, before the next one
    reason: str = ""
    section: str = "main"
    cue: str = ""  # a short coaching cue shown to the user


@lru_cache(maxsize=1)
def facts() -> dict[str, dict]:
    return {e["id"]: e for e in corpus.load_exercises()}


def _sides(exercise: dict) -> int:
    return 2 if exercise.get("is_unilateral") else 1


def validate_item(item: Item, asked_harder: bool = False, check_transition: bool = True) -> list[str]:
    errors: list[str] = []
    exercise = facts().get(item.exercise_id)
    if exercise is None:
        return [f"{item.exercise_id}: unknown exercise id"]
    name = item.exercise_id
    if item.level not in LEVELS:
        return [f"{name}: level must be one of {LEVELS}"]
    if item.section not in SECTIONS:
        return [f"{name}: section must be one of {SECTIONS}"]
    if (item.reps is None) == (item.seconds is None):
        return [f"{name}: give exactly one of reps or seconds"]

    raised = asked_harder and item.level == "harder"
    static = exercise.get("force_type") == "static"
    if item.reps is not None:
        if static:
            errors.append(f"{name}: a static hold must use seconds, not reps")
        low, high = REP_BANDS[item.level]
        high = HARDER_CAPS["reps"] if raised else high
        if not low <= item.reps <= high:
            errors.append(f"{name}: {item.reps} reps is outside the {item.level} band {low}-{high}")
    else:
        low, high = HOLD_BANDS[item.level]
        high = HARDER_CAPS["seconds"] if raised else high
        if not low <= item.seconds <= high:
            errors.append(f"{name}: {item.seconds} s is outside the {item.level} band {low}-{high}")
    if item.tempo_s is not None:
        if static:
            errors.append(f"{name}: a static hold has no tempo")
        elif not TEMPO_RANGE[0] <= item.tempo_s <= TEMPO_RANGE[1]:
            errors.append(f"{name}: tempo {item.tempo_s} s per rep is outside {TEMPO_RANGE}")

    sets_high = HARDER_CAPS["sets"] if asked_harder else SETS_RANGE[1]
    if not SETS_RANGE[0] <= item.sets <= sets_high:
        errors.append(f"{name}: {item.sets} sets is outside {SETS_RANGE[0]}-{sets_high}")
    if item.sets > 1 and not REST_RANGE[0] <= item.rest_s <= REST_RANGE[1]:  # rest is only used between sets
        errors.append(f"{name}: rest {item.rest_s} s is outside {REST_RANGE}")
    if check_transition and not TRANSITION_RANGE[0] <= item.transition_s <= TRANSITION_RANGE[1]:
        errors.append(f"{name}: transition {item.transition_s} s is outside {TRANSITION_RANGE}")
    return errors


def computable(items: list[Item]) -> bool:
    """True when every item has exactly one of reps or seconds, so its time can be worked out."""
    return all((item.reps is None) != (item.seconds is None) for item in items)


def validate_plan(items: list[Item], asked_harder: bool = False) -> list[str]:
    if not items:
        return ["the plan has no exercises"]
    # The pause after the last exercise is never used (not timed, not exported), so its value is not checked.
    return [
        error
        for index, item in enumerate(items)
        for error in validate_item(item, asked_harder, check_transition=index < len(items) - 1)
    ]


def _work_per_set(item: Item, tempo_override: float | None) -> float:
    if item.reps is not None:
        return item.reps * (tempo_override or item.tempo_s or DEFAULT_TEMPO_S)
    return float(item.seconds)


def estimate_duration(items: list[Item], tempo_override: float | None = None) -> dict:
    """Total time in seconds and minutes. tempo_override replaces the tempo of rep-based items."""
    work = rest = transition = 0.0
    for index, item in enumerate(items):
        sides = _sides(facts()[item.exercise_id])
        work += item.sets * sides * _work_per_set(item, tempo_override)
        rest += (item.sets - 1) * item.rest_s + item.sets * (sides - 1) * SWITCH_S
        if index < len(items) - 1:
            transition += item.transition_s
    total = work + rest + transition
    return {
        "work_s": work,
        "rest_s": rest,
        "transition_s": transition,
        "total_s": total,
        "minutes": total / 60,
    }


def calculate_calories(met: float, weight_kg: float, minutes: float) -> float:
    if met <= 0 or weight_kg <= 0 or minutes < 0:
        raise ValueError("met and weight_kg must be positive and minutes cannot be negative")
    return met * weight_kg * minutes / 60


def item_calories(item: Item, weight_kg: float) -> float:
    """Active time only (rest and transitions are not counted), at the exercise's own MET."""
    exercise = facts()[item.exercise_id]
    seconds = item.sets * _sides(exercise) * _work_per_set(item, None)
    return calculate_calories(float(exercise["met"]), weight_kg, seconds / 60)


def plan_calories(items: list[Item], weight_kg: float) -> float:
    return sum(item_calories(item, weight_kg) for item in items)
