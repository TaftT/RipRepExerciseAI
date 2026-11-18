"""The plan validator. The `check_plan` tool and the final validation node both use it."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import ability, corpus, prescription
from .filters import Constraints
from .prescription import Item

AREA_GROUPS = {
    "upper": {"chest", "back", "shoulders", "upper_arms", "lower_arms"},
    "lower": {"upper_legs", "lower_legs"},
    "core": {"core"},
}
DURATION_LOW = 0.85  # the plan must use at least 85% of the requested time


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    minutes: float | None = None
    minutes_at_3s: float | None = None
    minutes_at_5s: float | None = None
    duration_help: dict | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


DURATION_TARGET = 0.95  # aim near the top of the 85-100% window, so small drift still passes


def ways_to_fit(items: list[Item], duration_minutes: int, asked_harder: bool = False, limit: int = 3) -> list[dict]:
    """Edits that put the plan inside the time window while every value stays valid.

    Tries one change (sets, reps or seconds, rest, or every transition), and only if none works, two changes
    to different values. Closest to the middle of the window first, one suggestion per first-edited value.
    """
    low, high = duration_minutes * 60 * DURATION_LOW, duration_minutes * 60
    target = duration_minutes * 60 * DURATION_TARGET
    sets_high = prescription.HARDER_CAPS["sets"] if asked_harder else prescription.SETS_RANGE[1]
    last = len(items) - 1

    def one(index: int, **change):
        return lambda plan: [replace(i, **change) if n == index else i for n, i in enumerate(plan)]

    edits = []  # (what is edited, description, function from plan to plan)
    for index, item in enumerate(items):
        label = f"item {index + 1} ({item.exercise_id})"
        for sets in range(1, sets_high + 1):
            if sets != item.sets:
                edits.append(((index, "sets"), f"{label}: sets {item.sets} -> {sets}", one(index, sets=sets)))
        if item.reps is not None:
            for reps in range(1, prescription.HARDER_CAPS["reps"] + 1):
                if reps != item.reps:
                    edits.append(((index, "reps"), f"{label}: reps {item.reps} -> {reps}", one(index, reps=reps)))
        elif item.seconds is not None:
            for seconds in range(5, prescription.HARDER_CAPS["seconds"] + 1, 5):
                if seconds != item.seconds:
                    edits.append(((index, "seconds"), f"{label}: seconds {item.seconds} -> {seconds}", one(index, seconds=seconds)))
        if item.sets > 1:
            for rest in range(prescription.REST_RANGE[0], prescription.REST_RANGE[1] + 1, 5):
                if rest != item.rest_s:
                    edits.append(((index, "rest_s"), f"{label}: rest_s {item.rest_s} -> {rest}", one(index, rest_s=rest)))
    if last > 0:
        for transition in range(prescription.TRANSITION_RANGE[0], prescription.TRANSITION_RANGE[1] + 1, 5):
            def every(plan, transition=transition):
                return [replace(i, transition_s=transition) if n < last else i for n, i in enumerate(plan)]
            edits.append(("transitions", f"every transition_s except the last -> {transition}", every))

    def search(candidates):
        found = []
        for key, text, fn in candidates:
            plan = fn(items)
            total = prescription.estimate_duration(plan)["total_s"]
            if low <= total <= high and not prescription.validate_plan(plan, asked_harder):
                found.append((abs(total - target), key, text, total))
        return sorted(found, key=lambda f: f[0])

    found = search(edits)
    if not found:
        pairs = [
            (a_key, f"{a_text}; and {b_text}", lambda plan, a=a_fn, b=b_fn: b(a(plan)))
            for a_key, a_text, a_fn in edits for b_key, b_text, b_fn in edits if a_key != b_key
        ]
        found = search(pairs)
    chosen, seen = [], set()
    for _, key, text, total in found:
        if key in seen:
            continue
        seen.add(key)
        chosen.append({"edit": text, "new_minutes": round(total / 60, 2)})
        if len(chosen) == limit:
            break
    return chosen


def duration_help(items: list[Item], duration_minutes: int, asked_harder: bool = False) -> dict | None:
    """How far the plan is from the middle of the time window, and what each simple change would do.

    Pure arithmetic: the model still decides which change to make. Returns None when the plan is inside the window.
    """
    total = prescription.estimate_duration(items)["total_s"]
    low, high = duration_minutes * 60 * DURATION_LOW, duration_minutes * 60
    if low <= total <= high:
        return None
    sets_high = prescription.HARDER_CAPS["sets"] if asked_harder else prescription.SETS_RANGE[1]

    def delta(index: int, **change) -> int:
        trial = list(items)
        trial[index] = replace(items[index], **change)
        return round(prescription.estimate_duration(trial)["total_s"] - total)

    levers = []
    for index, item in enumerate(items):
        lever = {"item": index + 1, "id": item.exercise_id}
        if item.sets < sets_high:
            lever["one_more_set_s"] = delta(index, sets=item.sets + 1)
        if item.sets > 1:
            lever["one_fewer_set_s"] = delta(index, sets=item.sets - 1)
        if item.reps is not None:
            lever["one_more_rep_s"] = delta(index, reps=item.reps + 1)
        else:
            lever["five_more_seconds_s"] = delta(index, seconds=item.seconds + 5)
        levers.append(lever)
    gaps = max(len(items) - 1, 0)
    gap = round(duration_minutes * 60 * DURATION_TARGET - total)
    fits = ways_to_fit(items, duration_minutes, asked_harder)
    help_ = {
        "gap_s": gap,  # positive: add time, negative: remove time
        "target_minutes": round(duration_minutes * DURATION_TARGET, 2),
        "ways_to_fit": fits,
        "levers": levers,
        "ten_more_seconds_of_every_transition_s": 10 * gaps,
        "ten_more_seconds_of_every_rest_s": 10 * sum(i.sets - 1 for i in items),
        "note": "Each number is the change in total seconds. Keep every value inside its level's band.",
    }
    if not fits:
        main = [i for i in items if i.section == "main"] or items
        each = sum(prescription.estimate_duration([i])["total_s"] + i.transition_s for i in main) / len(main)
        count = max(1, round(abs(gap) / each))
        help_["change_exercise_count"] = {
            "add" if gap > 0 else "remove": count,
            "each_takes_about_s": round(each),
            "why": "no single edit to sets, reps, rest or transitions reaches the window; "
                   + ("add new, different exercises from your searches (2-3 sets each) and call check_plan"
                      if gap > 0 else "drop that many exercises and call check_plan"),
        }
    return help_


def groups_covered(body_part: str) -> set[str]:
    if body_part == "full_body":
        return set(AREA_GROUPS)
    return {group for group, parts in AREA_GROUPS.items() if body_part in parts}


def check_plan(
    items: list[Item],
    constraints: Constraints,
    duration_minutes: int | None = None,
    body_area: str = "full",
    asked_harder: bool = False,
    abilities: dict | None = None,
) -> CheckResult:
    result = CheckResult()
    facts = prescription.facts()
    if not items:
        result.errors.append("the plan has no exercises")
        return result
    unknown = [item.exercise_id for item in items if item.exercise_id not in facts]
    if unknown:
        result.errors.append(f"unknown exercise ids (use ids from search results): {sorted(set(unknown))}")
        return result

    result.errors.extend(prescription.validate_plan(items, asked_harder))
    result.errors.extend(ability.check_items(items, abilities or {}))
    for item in items:
        for reason in constraints.explain(corpus.metadata(facts[item.exercise_id])):
            result.errors.append(f"{item.exercise_id}: not allowed for this user, it {reason}")

    main = [item for item in items if item.section == "main"]
    if not main:
        result.errors.append("the plan needs a main block (at least one item with section 'main')")

    if body_area == "full" and main:
        covered: set[str] = set()
        for item in main:
            covered |= groups_covered(facts[item.exercise_id]["body_part"])
        missing = sorted(set(AREA_GROUPS) - covered)
        if missing:
            result.errors.append(f"a full-body workout needs main exercises for: {', '.join(missing)}")

    for item in items:
        if facts[item.exercise_id].get("is_unilateral") and sum(i.exercise_id == item.exercise_id for i in items) > 1:
            result.warnings.append(
                f"{item.exercise_id} is one-sided and both sides are already counted; "
                "list it once per round, not once per side"
            )
            break

    if not prescription.computable(items):
        return result  # the errors above already say which item lacks reps or seconds

    duration = prescription.estimate_duration(items)
    result.minutes = round(duration["minutes"], 2)
    result.minutes_at_3s = round(prescription.estimate_duration(items, tempo_override=3)["minutes"], 2)
    result.minutes_at_5s = round(prescription.estimate_duration(items, tempo_override=5)["minutes"], 2)
    if duration_minutes is not None:
        low = round(duration_minutes * DURATION_LOW, 2)
        if not low <= duration["minutes"] <= duration_minutes:
            helped = duration_help(items, duration_minutes, asked_harder)
            gap = helped["gap_s"]
            result.errors.append(
                f"total time is {result.minutes} min but it must be between {low} and {duration_minutes} min "
                f"(change the plan by about {'+' if gap > 0 else ''}{gap} s to reach the middle of the window)"
            )
            result.duration_help = helped
    return result
