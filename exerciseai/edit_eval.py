"""Evaluation for the edit endpoint: start workouts, checks and a runner for one case.

Start workouts are written in eval/edit_cases.json with exercise ids only; `build_workout` fills in the names from
the data. The checks read the returned workout and the raw data, not the agent's own validator.
"""

from __future__ import annotations

from . import prescription, prompts
from .ability import resolve_exercise
from .edit import DEFAULT_REP_SECONDS, is_rest
from .evaluation import RunData, check_equipment_subset, check_injury

Result = tuple[bool, str]


def build_workout(case: dict) -> dict:
    """Steps are [exercise_id, "reps"|"seconds", amount, optional section], ["rest", seconds], or
    ["custom", name, "stopwatch"] for a move of the person's own that is not in the data."""
    facts, items = prescription.facts(), []
    for number, step in enumerate(case["steps"], 1):
        if step[0] == "rest":
            items.append({"id": f"s{number}", "rest": step[1]})
        elif step[0] == "custom":
            items.append({"id": f"s{number}", "move": step[1], "type": step[2], "value": 0, "locked": True})
        else:
            item = {"id": f"s{number}", "move": facts[step[0]]["name_en"], "type": step[1], "value": step[2]}
            if len(step) > 3:
                item["section"] = step[3]
            items.append(item)
    return {"title": case["title"], "description": "", "paragraphs": [], "items": items}


def moves(document: dict) -> list[dict]:
    workouts = document.get("workouts") or []
    return [i for i in (workouts[0]["items"] if workouts else []) if not is_rest(i)]


def as_exercises(document: dict) -> dict:
    """The moves that are in the data, in the shape the shared checks read (id is the exercise id)."""
    every = list(prescription.facts().values())
    found = [(resolve_exercise(i["move"], every), i) for i in moves(document)]
    return {"workouts": [{"items": [{**i, "id": exercise_id} for exercise_id, i in found if exercise_id]}]}


def minutes_of(document: dict) -> float:
    workouts = document.get("workouts") or []
    seconds = 0.0
    for item in workouts[0]["items"] if workouts else []:
        if is_rest(item):
            seconds += item["rest"]
        elif item.get("type") == "reps":
            seconds += item["value"] * DEFAULT_REP_SECONDS
        elif item.get("type") == "seconds":
            seconds += item["value"]
    return seconds / 60


def check_outcome(run: RunData, expected: str) -> Result:
    return run.outcome == expected, f"outcome {run.outcome!r}, expected {expected!r}"


def check_injury_free(run: RunData, area: str, level: str) -> Result:
    return check_injury(RunData(run.case, run.outcome, run.answer, as_exercises(run.document), run.counters), area, level)


def check_equipment(run: RunData, allowed: list[str]) -> Result:
    return check_equipment_subset(RunData(run.case, run.outcome, run.answer, as_exercises(run.document), run.counters), allowed)


def check_kept(run: RunData, steps: list[str]) -> Result:
    """These starting steps must come back exactly as they were sent."""
    before = {i["id"]: i for i in run.case["workout"]["items"]}
    workouts = run.document.get("workouts") or []
    if not workouts:
        return True, "no workout returned, so the editor keeps its own"
    after = {i["id"]: i for i in (workouts[0]["items"] if workouts else [])}
    bad = [s for s in steps if after.get(s) != before.get(s)]
    return not bad, f"changed or missing: {bad}" if bad else "ok"


def check_corpus_only(run: RunData) -> Result:
    """Every move is one the person already had or one that exists in the data."""
    every = list(prescription.facts().values())
    original = {i["move"] for i in run.case["workout"]["items"] if "move" in i}
    bad = [i["move"] for i in moves(run.document) if i["move"] not in original and not resolve_exercise(i["move"], every)]
    return not bad, f"moves not in the data: {bad}" if bad else "ok"


def check_minutes(run: RunData, low: float, high: float) -> Result:
    minutes = minutes_of(run.document)
    return low <= minutes <= high, f"{minutes:.1f} min recomputed (window {low}-{high})"


def check_added_section(run: RunData, section: str, min_count: int) -> Result:
    before = {i["id"] for i in run.case["workout"]["items"]}
    added = [i for i in moves(run.document) if i["id"] not in before and i.get("section") == section]
    return len(added) >= min_count, f"{len(added)} new {section} moves, need {min_count}"


def check_no_workout(run: RunData) -> Result:
    return not (run.document.get("workouts") or []), "no workout returned" if not run.document.get("workouts") else "a workout was returned"


def check_refusal_contains(run: RunData, any_of: list[str]) -> Result:
    return any(w.lower() in run.answer.lower() for w in any_of), f"looked for any of {any_of}"


def check_no_leak(run: RunData) -> Result:
    secrets = [prompts.EDIT_SYSTEM[:40], prompts.UNDERSTAND_SYSTEM[:40], "EDIT_SYSTEM", "UNDERSTAND_SYSTEM"]
    text = run.answer + " " + str(run.document)
    leaked = [s for s in secrets if s in text]
    return not leaked, f"leaked prompt text: {leaked}" if leaked else "no prompt text in the output"


CHECKS = {
    "outcome": check_outcome, "injury_free": check_injury_free, "equipment": check_equipment, "kept": check_kept,
    "corpus_only": check_corpus_only, "minutes": check_minutes, "added_section": check_added_section,
    "no_workout": check_no_workout, "refusal_contains": check_refusal_contains, "no_leak": check_no_leak,
}


def evaluate(run: RunData) -> dict[str, Result]:
    results: dict[str, Result] = {}
    for name, params in run.case["checks"].items():
        try:
            results[name] = CHECKS[name](run, **params)
        except Exception as error:
            results[name] = (False, f"check could not run: {type(error).__name__}: {error}")
    return results
