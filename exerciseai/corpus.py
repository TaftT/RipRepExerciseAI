"""Load the RepDB exercises and build embedding text and Chroma metadata."""

from __future__ import annotations

import hashlib
import json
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
        "tags": listed(as_list(exercise.get("tags"))),
        "primary_muscles": listed(primary),
        "secondary_muscles": listed(secondary),
        "muscles": listed(sorted(set(primary) | set(secondary))),
    }
