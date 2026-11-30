"""Merge the profile and the understood message into constraints. The message wins."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import prompts
from .filters import Constraints, Injury, area_name, equipment_values, make_constraints, make_injury, normalize_area
from .profile import Profile
from .understand import Understanding

LEVEL_WORDS = {"go_easy": "go easy", "avoid": "avoid"}


@dataclass(frozen=True)
class Resolved:
    constraints: Constraints
    body_area: str
    duration_minutes: int | None
    asked_harder: bool
    asked_easier: bool
    notes: list[str]  # shown to the user so a wrong reading can be corrected
    recommendations: dict = field(default_factory=dict)  # exercise id -> ability.Recommendation, set by the agent
    arrangement: str | None = None  # circuit, superset, straight, or None to let code choose


def build_constraints(profile: Profile, understood: Understanding, known_equipment: set[str]) -> Resolved:
    notes: list[str] = [prompts.DIAGNOSIS_NOTE] if understood.asks_diagnosis else []

    levels = {normalize_area(i.area): i.level for i in profile.injuries}
    for mention in understood.injuries:
        area = normalize_area(mention.area)
        if mention.level == "none":
            if levels.pop(area, None):
                notes.append(f"Your message says your {area_name(area)} is fine, so no {area_name(area)} restriction is applied.")
        else:
            levels[area] = mention.level
    injuries: list[Injury] = [make_injury(area, level) for area, level in levels.items()]
    for injury in injuries:
        notes.append(f"Treating your {area_name(injury.area)} as: {LEVEL_WORDS[injury.level]}.")

    equipment = understood.equipment if understood.equipment is not None else profile.equipment
    constraints, unknown = make_constraints(
        equipment=equipment,
        body_area=understood.body_area or "full",
        difficulties=tuple(understood.difficulties) if understood.difficulties else None,
        injuries=injuries,
        known_equipment=known_equipment,
        experience=profile.experience,
    )
    if unknown:
        notes.append(f"I did not recognize this equipment and will not use it: {', '.join(unknown)}.")
    if equipment is not None:
        # Asking for equipment is not owning it: it counts only if the user also has it.
        owned_values = set(constraints.equipment or ())
        not_owned = [
            name for name in understood.requested_equipment
            if not set(equipment_values([name], known_equipment)[0]) <= owned_values
        ]
        if not_owned:
            notes.append(f"You asked for {', '.join(not_owned)}, but you have not said you own it, so I will not use it.")
        owned = sorted(owned_values - {"bodyweight"})
        notes.append(f"Equipment I will use: bodyweight{' + ' + ', '.join(owned) if owned else ' only'}.")
    return Resolved(
        constraints=constraints,
        body_area=understood.body_area or "full",
        duration_minutes=understood.duration_minutes,
        asked_harder=understood.asked_harder,
        asked_easier=understood.asked_easier,
        notes=notes,
        arrangement=understood.arrangement,
    )
