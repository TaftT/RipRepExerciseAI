"""The plan validator. The `check_plan` tool and the final validation node both use it."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import corpus, prescription
from .filters import Constraints
from .prescription import Item

AREA_GROUPS = {
    "upper": {"chest", "back", "shoulders", "upper_arms", "lower_arms"},
    "lower": {"upper_legs", "lower_legs"},
    "core": {"core"},
}
DURATION_LOW = 0.9  # the plan must use at least 90% of the requested time


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    minutes: float | None = None
    minutes_at_3s: float | None = None
    minutes_at_5s: float | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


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
            result.errors.append(
                f"total time is {result.minutes} min but it must be between {low} and {duration_minutes} min"
            )
    return result
