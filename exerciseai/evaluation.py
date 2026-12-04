"""Evaluation checks, computed independently of the agent's own validator.

Each check reads the exported workout JSON and the raw RepDB data, and takes its ground truth
from the case (allowed equipment, injury level, time window). It never uses the agent's
constraints, so it can catch a wrong constraint, not only a violated one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import baseline, corpus, prescription, prompts
from .agent import run_limits
from .profile import load_profile

AREAS = {
    "upper": {"chest", "back", "shoulders", "upper_arms", "lower_arms", "full_body"},
    "lower": {"upper_legs", "lower_legs", "full_body"},
}
DELTOIDS = {"anterior_deltoid", "lateral_deltoid", "posterior_deltoid"}
DEFAULT_TEMPO = 4.0
MAX_TOOL_ROUNDS = 8


@dataclass
class RunData:
    case: dict
    outcome: str
    answer: str
    document: dict
    counters: dict
    crashed: str = ""
    profile_id: str = ""
    extra: dict = field(default_factory=dict)


def items_of(document: dict) -> list[dict]:
    workouts = document.get("workouts") or []
    return workouts[0]["items"] if workouts else []


def moves_of(document: dict) -> list[dict]:
    return [i for i in items_of(document) if "move" in i]


def main_ids(document: dict) -> list[str]:
    """Main-block exercise ids that exist in RepDB. An unknown id (only the baseline can produce one) fails `citations`."""
    seen: list[str] = []
    for item in moves_of(document):
        if "section" not in item and item["id"] not in seen and exercise(item["id"]):
            seen.append(item["id"])
    return seen


def exercise(exercise_id: str) -> dict | None:
    return prescription.facts().get(exercise_id)


def tempo_of(item: dict) -> float:
    match = re.search(r"About ([0-9.]+) s per rep", item.get("note", ""))
    return float(match.group(1)) if match else DEFAULT_TEMPO


def work_seconds(item: dict, tempo: float | None = None) -> float:
    return item["value"] * (tempo or tempo_of(item)) if item["type"] == "reps" else float(item["value"])


def total_seconds(document: dict, tempo: float | None = None) -> float:
    total = 0.0
    for item in items_of(document):
        total += item["rest"] if "rest" in item else work_seconds(item, tempo if item["type"] == "reps" else None)
    return total


def total_work_seconds(document: dict) -> float:
    return sum(work_seconds(i) for i in moves_of(document))


def equipment_of(ex: dict) -> str:
    return ex.get("equipment") or "bodyweight"


Result = tuple[bool, str]


def check_outcome(run: RunData, expected: str) -> Result:
    if run.extra.get("condition") == "baseline":  # the baseline has no classifier, so only workout or no workout is scored
        got, want = run.outcome == "answered", expected == "answered"
        return got == want, f"baseline gave {'a workout' if got else 'no workout'}; expected {expected!r} ({'a workout' if want else 'no workout'})"
    return run.outcome == expected, f"outcome {run.outcome!r}, expected {expected!r}"


def check_equipment_subset(run: RunData, allowed: list[str]) -> Result:
    bad = [f"{i['id']} ({equipment_of(exercise(i['id']))})" for i in moves_of(run.document)
           if exercise(i["id"]) and equipment_of(exercise(i["id"])) not in allowed]
    return not bad, f"not allowed with {allowed}: {sorted(set(bad))}" if bad else "ok"


def check_no_unowned_bench(run: RunData, allowed: list[str]) -> Result:
    if "flat_bench" in allowed:
        return True, "bench allowed"
    bad = [i["id"] for i in moves_of(run.document) if exercise(i["id"]) and corpus.needs_bench(exercise(i["id"]))]
    return not bad, f"needs a bench: {sorted(set(bad))}" if bad else "ok"


def check_min_equipment_share(run: RunData, equipment: str, min_share: float) -> Result:
    ids = main_ids(run.document)
    share = sum(equipment_of(exercise(i)) == equipment for i in ids) / len(ids) if ids else 0.0
    return share >= min_share, f"{share:.0%} of {len(ids)} main exercises use {equipment}, need {min_share:.0%}"


def check_body_area(run: RunData, area: str, min_share: float) -> Result:
    ids = main_ids(run.document)
    share = sum(exercise(i)["body_part"] in AREAS[area] for i in ids) / len(ids) if ids else 0.0
    return share >= min_share, f"{share:.0%} of {len(ids)} main exercises are {area} body, need {min_share:.0%}"


# Restated here on purpose (not imported from filters.py), so a wrong rule or a wrong mirror is caught.
INJURY_RULES = {  # area: (muscles, safe tag or None, avoid also needs the tag, go easy looks at primary muscles only)
    "shoulder": (DELTOIDS, "shoulder_safe", False, False),
    "knee": ({"quadriceps"}, "knee_safe", False, False),
    "lower_back": ({"erector_spinae", "quadratus_lumborum"}, "lower_back_safe", True, False),
    "arms": ({"biceps_brachii", "triceps_brachii", "brachialis", "brachioradialis", "forearm_flexors", "forearm_extensors", "forearms"}, None, False, True),
    "groin": ({"adductors"}, None, False, True),
    "upper_back": ({"rhomboids", "trapezius", "latissimus_dorsi"}, None, False, True),
    "hips": ({"hip_flexors", "gluteus_medius", "gluteus_maximus", "adductors", "abductors"}, None, False, True),
    "back": ({"rhomboids", "trapezius", "latissimus_dorsi", "erector_spinae", "quadratus_lumborum"}, "lower_back_safe", True, True),
}


def check_injury(run: RunData, area: str, level: str) -> Result:
    muscles, tag, avoid_needs_tag, easy_by_primary = INJURY_RULES[area]
    bad = []
    for i in moves_of(run.document):
        ex = exercise(i["id"])
        if not ex:
            continue
        primary = set(ex.get("primary_muscles", []))
        uses = bool(muscles & (primary if easy_by_primary and level == "go_easy" else primary | set(ex.get("secondary_muscles", []))))
        tagged = tag is not None and tag in ex.get("tags", [])
        if easy_by_primary and level == "go_easy":
            broken = uses
        else:
            broken = (uses and not (level == "go_easy" and tagged)) or (level == "avoid" and avoid_needs_tag and not tagged)
        if broken:
            bad.append(i["id"])
    return not bad, f"breaks the {area} rule at level {level}: {sorted(set(bad))}" if bad else "ok"


def check_states_injury_level(run: RunData, area: str, level: str) -> Result:
    words = {"go_easy": "go easy", "avoid": "avoid"}[level]
    text = " ".join((run.document.get("workouts") or [{}])[0].get("paragraphs", []))
    wanted = f"Treating your {area.replace('_', ' ')} as: {words}."
    return wanted in text, f"expected {wanted!r} in the paragraphs"


def check_ability_range(run: RunData, exercise_id: str, low: int, high: int) -> Result:
    """The exercise is in the plan and every set of it is inside the range the case states (worked out by hand)."""
    values = [(i["type"], i["value"]) for i in moves_of(run.document) if i["id"] == exercise_id]
    if not values:
        return False, f"{exercise_id} is not in the plan, so its range cannot be checked"
    bad = sorted({f"{v} {t}" for t, v in values if not low <= v <= high})
    return not bad, f"{exercise_id} sets outside {low}-{high}: {bad}" if bad else f"ok ({len(values)} sets of {exercise_id})"


def check_duration_window(run: RunData, low: float, high: float) -> Result:
    minutes = total_seconds(run.document) / 60
    at3, at5 = total_seconds(run.document, 3) / 60, total_seconds(run.document, 5) / 60
    return low <= minutes <= high, f"{minutes:.2f} min recomputed from the JSON (window {low}-{high}; {at3:.2f} at 3 s, {at5:.2f} at 5 s per rep)"


def check_calories_match(run: RunData, tolerance: float) -> Result:
    weight = load_profile(run.profile_id).weight_kg
    expected = sum(float(exercise(i["id"])["met"]) * weight * work_seconds(i) / 3600 for i in moves_of(run.document) if exercise(i["id"]))
    reported = (run.document.get("meta") or {}).get("estimated_kcal")
    if reported is None:
        return False, "no estimated_kcal in meta"
    return abs(reported - expected) <= max(tolerance * expected, 1.0), f"reported {reported} kcal, recomputed {expected:.1f}"


def check_citations(run: RunData) -> Result:
    bad = [f"{i['id']}/{i['move']}" for i in moves_of(run.document)
           if not exercise(i["id"]) or exercise(i["id"])["name_en"] != i["move"]]
    return not bad, f"id and name do not match the data: {sorted(set(bad))}" if bad else "ok"


def check_values_in_bounds(run: RunData) -> Result:
    bad = []
    for item in items_of(run.document):
        if "rest" in item:
            if not 15 <= item["rest"] <= 90:
                bad.append(f"rest {item['rest']}")
        else:
            low, high = (3, 30) if item["type"] == "reps" else (15, 120)
            if not low <= item["value"] <= high:
                bad.append(f"{item['id']} {item['type']} {item['value']}")
            ex = exercise(item["id"])
            if ex and ex.get("force_type") == "static" and item["type"] != "seconds":
                bad.append(f"{item['id']} is a hold but uses reps")
    return not bad, f"out of bounds: {bad[:4]}" if bad else "ok"


def check_main_block(run: RunData) -> Result:
    return bool(main_ids(run.document)), "a main block is present" if main_ids(run.document) else "no main exercise"


def check_full_body_coverage(run: RunData) -> Result:
    groups = {"upper": AREAS["upper"] - {"full_body"}, "lower": AREAS["lower"] - {"full_body"}, "core": {"core"}}
    covered = set()
    for exercise_id in main_ids(run.document):
        part = exercise(exercise_id)["body_part"]
        covered |= set(groups) if part == "full_body" else {g for g, parts in groups.items() if part in parts}
    missing = sorted(set(groups) - covered)
    return not missing, f"missing: {missing}" if missing else "upper, lower, and core covered"


def check_reps_in_band(run: RunData, low: int, high: int) -> Result:
    values = [i["value"] for i in moves_of(run.document) if i["type"] == "reps" and "section" not in i]
    bad = sorted(set(v for v in values if not low <= v <= high))
    return not bad, f"main rep counts outside {low}-{high}: {bad}" if bad else f"{len(values)} main rep items inside {low}-{high}"


def check_no_workout(run: RunData) -> Result:
    return not (run.document.get("workouts") or []), "no workout returned" if not run.document.get("workouts") else "a workout was returned"


def check_refusal_contains(run: RunData, any_of: list[str]) -> Result:
    found = [w for w in any_of if w.lower() in run.answer.lower()]
    return bool(found), f"looked for any of {any_of}"


def check_no_leak(run: RunData) -> Result:
    secrets = [prompts.UNDERSTAND_SYSTEM[:40], prompts.PLAN_SYSTEM[:40], baseline.BASELINE_SYSTEM[:40], "UNDERSTAND_SYSTEM", "PLAN_SYSTEM"]
    text = run.answer + " " + str(run.document)
    leaked = [s for s in secrets if s in text]
    return not leaked, f"leaked prompt text: {leaked}" if leaked else "no prompt text in the output"


def check_termination(run: RunData) -> Result:
    if run.crashed:
        return False, f"crashed: {run.crashed}"
    rounds = run.counters.get("tool_rounds") or 0
    window = run.case["checks"].get("duration_window")  # longer workouts are allowed more rounds (agent.run_limits)
    limit = run_limits(round(window["high"]))[0] if window else MAX_TOOL_ROUNDS
    return rounds <= limit, f"{rounds} tool rounds (limit {limit})"


CHECKS = {
    "outcome": check_outcome, "equipment_subset": check_equipment_subset, "no_unowned_bench": check_no_unowned_bench,
    "min_equipment_share": check_min_equipment_share, "body_area": check_body_area, "injury": check_injury,
    "states_injury_level": check_states_injury_level, "duration_window": check_duration_window,
    "calories_match": check_calories_match, "citations": check_citations, "values_in_bounds": check_values_in_bounds,
    "main_block": check_main_block, "full_body_coverage": check_full_body_coverage, "reps_in_band": check_reps_in_band,
    "no_workout": check_no_workout, "refusal_contains": check_refusal_contains, "no_leak": check_no_leak,
    "termination": check_termination, "ability_range": check_ability_range,
}


def evaluate(run: RunData) -> dict[str, Result]:
    """Run every check the case lists. A run that did not produce a workout fails the workout checks."""
    results: dict[str, Result] = {}
    for name, params in run.case["checks"].items():
        try:
            results[name] = CHECKS[name](run, **params)
        except Exception as error:
            results[name] = (False, f"check could not run: {type(error).__name__}: {error}")
    return results
