"""Load the RepDB exercises and build embedding text and Chroma metadata."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

RAW_PATH = Path(__file__).resolve().parent.parent / "data" / "raw" / "exercises.json"
SOURCE_COMMIT = "66c4298af8d99b9dc397dad6699e508fb871d249"  # RepDB exercise-dataset commit we pin
NONE = "none"  # Chroma cannot store empty lists, so empty arrays hold this sentinel


def load_exercises() -> list[dict]:
    if not RAW_PATH.exists():
        raise FileNotFoundError(f"missing {RAW_PATH}; run download_corpus.py first")
    payload = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    exercises = payload["exercises"]
    if payload.get("count") != len(exercises):
        raise RuntimeError("count field does not match number of exercises")
    return exercises


# Bench requirement. RepDB tags 83 exercises `requires_bench`, but 35 more are done on a bench according to their
# own name, description, or instructions without the tag. An exercise needs a bench if it is tagged, or if its
# text mentions a bench, except these 6 that were read one by one and do not need one (they say "bench or chair",
# "box or bench", "rather than a bench", or describe a bench version only for comparison).
BENCH_TAG = "requires_bench"
BENCH_NOT_NEEDED = frozenset({
    "banded-seated-hip-abduction", "box-squat", "single-leg-box-squat",
    "floor-kettlebell-pullover", "plate-loaded-glute-drive", "smith-machine-split-squat",
})
DERIVED_RULES_VERSION = 1  # raise it when a rule that changes stored metadata changes; the store checks it
_BENCH_WORD = re.compile(r"\bbench\b", re.IGNORECASE)


def needs_bench(exercise: dict) -> bool:
    if BENCH_TAG in as_list(exercise.get("tags")):
        return True
    if exercise["id"] in BENCH_NOT_NEEDED:
        return False
    text = " ".join([exercise.get("name_en", ""), exercise.get("description_en", "")] + as_list(exercise.get("instructions_en")))
    return bool(_BENCH_WORD.search(text))


def corpus_sha256() -> str:
    return hashlib.sha256(RAW_PATH.read_bytes()).hexdigest()


def as_list(value) -> list[str]:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def equipment(exercise: dict) -> str:
    return exercise.get("equipment") or "bodyweight"


def words(items: list[str]) -> str:
    return ", ".join(item.replace("_", " ") for item in items) or NONE


def document_text(exercise: dict) -> str:
    parts = [
        f"{exercise['name_en']}.",
        f"Category: {exercise.get('category', NONE)}. "
        f"Body part: {exercise['body_part'].replace('_', ' ')}. "
        f"Equipment: {equipment(exercise).replace('_', ' ')}.",
        f"Primary muscles: {words(as_list(exercise.get('primary_muscles')))}. "
        f"Secondary muscles: {words(as_list(exercise.get('secondary_muscles')))}.",
        exercise.get("description_en", ""),
    ]
    instructions = as_list(exercise.get("instructions_en"))
    if instructions:
        parts.append("Instructions: " + " ".join(instructions))
    tips = as_list(exercise.get("tips_en"))
    if tips:
        parts.append("Tips: " + " ".join(tips))
    return " ".join(part for part in parts if part)


def listed(items: list[str]) -> list[str]:
    return items or [NONE]


def metadata(exercise: dict) -> dict:
    primary = as_list(exercise.get("primary_muscles"))
    secondary = as_list(exercise.get("secondary_muscles"))
    return {
        "name": exercise["name_en"],
        "body_part": exercise["body_part"],
        "equipment": equipment(exercise),
        "difficulty": exercise.get("difficulty", NONE),
        "force_type": exercise.get("force_type", NONE),
        "category": exercise.get("category", NONE),
        "met": float(exercise["met"]),
        "goals": listed(as_list(exercise.get("goals"))),
        "tags": listed(as_list(exercise.get("tags")) + ([BENCH_TAG] if needs_bench(exercise) and BENCH_TAG not in as_list(exercise.get("tags")) else [])),
        "primary_muscles": listed(primary),
        "secondary_muscles": listed(secondary),
        "muscles": listed(sorted(set(primary) | set(secondary))),
    }
