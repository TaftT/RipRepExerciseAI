"""Turn a user's constraints into a Chroma filter, with a Python mirror for validation.

Code, not the model, decides what may be recommended. `Constraints.where()` filters
before ranking; `Constraints.allows()` checks any exercise's metadata the same way.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import corpus

# full_body exercises count toward upper, lower, and core requests.
BODY_AREAS: dict[str, tuple[str, ...] | None] = {
    "upper": ("chest", "back", "shoulders", "upper_arms", "lower_arms", "full_body"),
    "lower": ("upper_legs", "lower_legs", "full_body"),
    "core": ("core", "full_body"),
    "full": None,
}

EQUIPMENT_SYNONYMS = {
    "band": ("resistance_band", "loop_band"),
    "bands": ("resistance_band", "loop_band"),
    "bench": ("flat_bench",),
    "pullup_bar": ("pull_up_bar",),
    "none": (),
    "no_equipment": (),
}

# Areas we can filter safely. Knee, shoulder, and lower back each have RepDB's positive safe tag and a muscle list that
# really captures the loading. "avoid" excludes every exercise that lists one of the muscles; for the lower back the
# muscle list alone misses exercises (bent-over rows do not list the erector spinae), so "avoid" also requires the safe tag.
# Arms, groin, upper back, hips, and back (whole) have no safe tag, but their load is a matter of which muscles work, which
# RepDB lists: "go easy" excludes exercises where those muscles are primary movers; "avoid" excludes any exercise that lists
# them, primary or secondary. Wrist, elbow, ankle, neck, and feet are NOT defined: RepDB has no safe tag for them and muscle
# lists do not capture weight-bearing or impact (a "wrist avoid" by forearm muscles would still allow push-ups and planks),
# so those fail safely instead of being guessed. See docs/SOURCES.md.
INJURY_AREAS = {
    "shoulder": {
        "tag": "shoulder_safe",
        "muscles": ("anterior_deltoid", "lateral_deltoid", "posterior_deltoid"),
        "avoid_needs_tag": False,
    },
    "knee": {
        "tag": "knee_safe",
        "muscles": ("quadriceps",),
        "avoid_needs_tag": False,
    },
    "lower_back": {
        "tag": "lower_back_safe",
        "muscles": ("erector_spinae", "quadratus_lumborum"),
        "avoid_needs_tag": True,
    },
    "arms": {
        "tag": None,
        "muscles": ("biceps_brachii", "triceps_brachii", "brachialis", "brachioradialis", "forearm_flexors", "forearm_extensors", "forearms"),
        "avoid_needs_tag": False,
    },
    "groin": {"tag": None, "muscles": ("adductors",), "avoid_needs_tag": False},
    "upper_back": {
        "tag": None,
        "muscles": ("rhomboids", "trapezius", "latissimus_dorsi"),
        "avoid_needs_tag": False,
    },
    "hips": {
        "tag": None,
        "muscles": ("hip_flexors", "gluteus_medius", "gluteus_maximus", "adductors", "abductors"),
        "avoid_needs_tag": False,
    },
    # The whole back: the upper-back muscles and the lower-back muscles, and "avoid" also needs the lower-back safe tag.
    "back": {
        "tag": "lower_back_safe",
        "muscles": ("rhomboids", "trapezius", "latissimus_dorsi", "erector_spinae", "quadratus_lumborum"),
        "avoid_needs_tag": True,
        "go_easy_by": "primary",
    },
}
AREA_ALIASES = {
    "lower back": "lower_back", "low back": "lower_back", "lumbar": "lower_back", "lumbar spine": "lower_back",
    "arm": "arms", "upper arm": "arms", "forearm": "arms", "hip": "hips", "adductor": "groin",
    "upper back": "upper_back", "mid back": "upper_back", "whole back": "back", "back": "back",
}
INJURY_LEVELS = ("go_easy", "avoid")

# Exercises that need a bench (corpus.needs_bench: tagged, or done on a bench per their text) need one whatever
# their equipment value says.
BENCH = "flat_bench"
BENCH_TAG = corpus.BENCH_TAG


class UnsupportedInjury(ValueError):
    pass


@dataclass(frozen=True)
class Injury:
    area: str
    level: str

    def __post_init__(self) -> None:
        if self.area not in INJURY_AREAS:
            raise UnsupportedInjury(f"no injury rule for {self.area!r}; supported: {list(INJURY_AREAS)}")
        if self.level not in INJURY_LEVELS:
            raise ValueError(f"level must be one of {INJURY_LEVELS}")


def normalize_area(area: str) -> str:
    key = area.strip().lower().replace("_", " ").replace("-", " ").removesuffix("s")
    return AREA_ALIASES.get(key, key.replace(" ", "_"))


def area_name(area: str) -> str:
    return area.replace("_", " ")


def make_injury(area: str, level: str) -> Injury:
    return Injury(normalize_area(area), level)


def equipment_values(names: list[str], known: set[str]) -> tuple[list[str], list[str]]:
    """Map the user's words to dataset values. Bodyweight is always allowed."""
    allowed = {"bodyweight"}
    unknown = []
    for name in names:
        key = name.strip().lower().replace("-", "_").replace(" ", "_")
        if key in EQUIPMENT_SYNONYMS:
            allowed.update(EQUIPMENT_SYNONYMS[key])
            continue
        match = next((v for v in (key, key.removesuffix("s")) if v in known), None)
        if match:
            allowed.add(match)
        else:
            unknown.append(name)
    return sorted(allowed), unknown


def _all_of(conditions: list[dict]) -> dict:
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}


def _any_of(conditions: list[dict]) -> dict:
    return conditions[0] if len(conditions) == 1 else {"$or": conditions}


def _muscle_free(area: dict, field: str = "muscles") -> dict:
    return _all_of([{field: {"$not_contains": m}} for m in area["muscles"]])


def _go_easy_by_primary(area: dict) -> bool:
    """Areas without a safe tag go easy by primary muscles only; tagged areas allow tagged exercises."""
    return area["tag"] is None or area.get("go_easy_by") == "primary"


@dataclass(frozen=True)
class Constraints:
    equipment: tuple[str, ...] | None = None  # dataset values; None means no limit
    body_parts: tuple[str, ...] | None = None
    difficulties: tuple[str, ...] | None = None
    injuries: tuple[Injury, ...] = ()

    def where(self) -> dict | None:
        conditions: list[dict] = []
        if self.equipment is not None:
            conditions.append({"equipment": {"$in": list(self.equipment)}})
            if BENCH not in self.equipment:
                conditions.append({"tags": {"$not_contains": BENCH_TAG}})
        if self.body_parts is not None:
            conditions.append({"body_part": {"$in": list(self.body_parts)}})
        if self.difficulties is not None:
            conditions.append({"difficulty": {"$in": list(self.difficulties)}})
        for injury in self.injuries:
            area = INJURY_AREAS[injury.area]
            if injury.level == "avoid":
                conditions.append(_muscle_free(area))
                if area["avoid_needs_tag"]:
                    conditions.append({"tags": {"$contains": area["tag"]}})
            elif _go_easy_by_primary(area):
                conditions.append(_muscle_free(area, "primary_muscles"))
            else:
                conditions.append(_any_of([{"tags": {"$contains": area["tag"]}}, _muscle_free(area)]))
        return _all_of(conditions) if conditions else None

    def explain(self, meta: dict) -> list[str]:
        """Reasons this exercise is not allowed; empty means allowed. `allows` is the Python mirror of `where`."""
        reasons = []
        if self.equipment is not None and meta["equipment"] not in self.equipment:
            reasons.append(f"needs {meta['equipment']}, which the user does not have")
        if self.equipment is not None and BENCH not in self.equipment and BENCH_TAG in meta["tags"]:
            reasons.append("needs a bench, which the user does not have")
        if self.body_parts is not None and meta["body_part"] not in self.body_parts:
            reasons.append(f"body part {meta['body_part']} is outside the requested area")
        if self.difficulties is not None and meta["difficulty"] not in self.difficulties:
            reasons.append(f"difficulty {meta['difficulty']} is not permitted for this user")
        for injury in self.injuries:
            area = INJURY_AREAS[injury.area]
            uses_area = any(m in meta["muscles"] for m in area["muscles"])
            tagged = area["tag"] is not None and area["tag"] in meta["tags"]
            level = injury.level.replace("_", " ")
            if injury.level == "go_easy" and _go_easy_by_primary(area):
                if any(m in meta["primary_muscles"] for m in area["muscles"]):
                    reasons.append(f"mainly works the {area_name(injury.area)} (injury level: {level})")
            elif uses_area and not (injury.level == "go_easy" and tagged):
                reasons.append(f"loads the {area_name(injury.area)} (injury level: {level})")
            elif injury.level == "avoid" and area["avoid_needs_tag"] and not tagged:
                reasons.append(f"is not marked safe for the {area_name(injury.area)} (injury level: {level})")
        return reasons

    def allows(self, meta: dict) -> bool:
        return not self.explain(meta)


def permitted_difficulties(experience: str) -> tuple[str, ...]:
    """The agent picks difficulties, but code never allows advanced exercises unless the user is advanced."""
    if experience == "advanced":
        return ("beginner", "intermediate", "advanced")
    return ("beginner", "intermediate")


def clamp_difficulties(requested: tuple[str, ...] | None, experience: str) -> tuple[str, ...]:
    permitted = permitted_difficulties(experience)
    chosen = tuple(d for d in (requested or permitted) if d in permitted)
    return chosen or permitted


def make_constraints(
    equipment: list[str] | None = None,
    body_area: str = "full",
    difficulties: tuple[str, ...] | None = None,
    injuries: list[Injury] | None = None,
    known_equipment: set[str] | None = None,
    experience: str = "beginner",
) -> tuple[Constraints, list[str]]:
    """Build constraints from user-facing values; also return equipment words we could not map."""
    if body_area not in BODY_AREAS:
        raise ValueError(f"body_area must be one of {list(BODY_AREAS)}")
    unknown: list[str] = []
    values = None
    if equipment is not None:
        values, unknown = equipment_values(equipment, known_equipment or set())
    constraints = Constraints(
        equipment=tuple(values) if values is not None else None,
        body_parts=BODY_AREAS[body_area],
        difficulties=clamp_difficulties(difficulties, experience),
        injuries=tuple(injuries or ()),
    )
    return constraints, unknown
