"""Convert RepDB exercises to the workout app's move format.

For in-app use only (RepDB license term 3): the output is a derived dataset, so it is
written to a gitignored folder and must not be republished or served as a dataset or API.
"""

from __future__ import annotations

from . import corpus

ACTIVITY = "Workout"
IMAGE_BASE = f"https://raw.githubusercontent.com/RepDB/exercise-dataset/{corpus.SOURCE_COMMIT}"
ATTRIBUTION = "Exercise data by RepDB (repdb.co)"

AREA_TAGS = {
    "upper_legs": "legs", "lower_legs": "legs", "chest": "chest", "back": "back", "shoulders": "shoulders",
    "upper_arms": "arms", "lower_arms": "arms", "core": "core", "full_body": "full body",
}
# Anything not listed becomes its key with underscores turned into spaces.
EQUIPMENT_NAMES = {
    "flat_bench": "bench", "ez_bar": "EZ bar", "pull_up_bar": "pull-up bar", "plates": "weight plate",
    "cable": "cable machine", "rings": "gymnastic rings", "rower": "rowing machine", "bosu_ball": "BOSU ball",
    "leg_curl": "leg curl machine", "leg_extension": "leg extension machine", "leg_press": "leg press machine",
    "hack_squat": "hack squat machine", "pec_deck": "pec deck machine", "glute_ham_developer": "glute-ham developer",
    "ski_erg": "ski erg", "air_bike": "air bike",
}
DEFAULT_REPS = 10  # middle of the CDC 8-12 band
DEFAULT_SECONDS = 30  # start of our default timed band
DEFAULT_REP_SECONDS = 4  # our default tempo


def equipment_name(key: str) -> str:
    return EQUIPMENT_NAMES.get(key, key.replace("_", " "))


def equipment_list(exercise: dict) -> list[str]:
    names = []
    if exercise.get("equipment"):
        names.append(equipment_name(exercise["equipment"]))
    if "requires_bench" in corpus.as_list(exercise.get("tags")) and "bench" not in names:
        names.append("bench")
    return names


def tags(exercise: dict) -> list[str]:
    values = [AREA_TAGS[exercise["body_part"]], exercise.get("category"), exercise.get("difficulty")]
    return [v for i, v in enumerate(values) if v and v not in values[:i]]


def how_to(exercise: dict) -> str:
    text = " ".join(corpus.as_list(exercise.get("instructions_en")))
    tips = " ".join(corpus.as_list(exercise.get("tips_en")))
    return f"{text} Tip: {tips}".strip() if tips else text


def timed(exercise: dict) -> bool:
    return exercise.get("force_type") == "static" or exercise.get("category") == "cardio"


def image_url(exercise: dict, image_base: str = IMAGE_BASE, pose: str = "start") -> str:
    flat = (exercise.get("images") or {}).get("flat", {})
    path = flat.get(pose) or flat.get("main") or flat.get("start") or flat.get("peak") or ""
    return f"{image_base.rstrip('/')}/{path}" if path else ""


def build_move(exercise: dict, image_base: str = IMAGE_BASE, pose: str = "start") -> dict:
    move = {
        "id": exercise["id"],
        "activity": ACTIVITY,
        "name": exercise["name_en"],
        "tags": tags(exercise),
        "equipment": equipment_list(exercise),
        "howTo": how_to(exercise),
        "suggested": {"type": "seconds", "value": DEFAULT_SECONDS} if timed(exercise) else {"type": "reps", "value": DEFAULT_REPS},
    }
    if not timed(exercise):
        move["repSeconds"] = DEFAULT_REP_SECONDS
    move["imageUrl"] = image_url(exercise, image_base, pose)
    return move


def build_moves(exercises: list[dict], image_base: str = IMAGE_BASE, pose: str = "start") -> dict:
    moves = sorted((build_move(e, image_base, pose) for e in exercises), key=lambda m: (m["name"].lower(), m["id"]))
    return {"attribution": ATTRIBUTION, "moves": moves}
