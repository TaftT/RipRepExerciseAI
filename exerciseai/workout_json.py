"""Export a validated plan as the workout app's JSON: one item per move and per set, rests as their own items.

The model writes only the text fields (title, description, paragraphs, cues). Everything else,
including every number, is produced here from the validated plan.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from . import prescription
from .prescription import DEFAULT_TEMPO_S, SWITCH_S, Item

LIMITS = {"title": 60, "description": 160, "paragraph": 300, "paragraphs": 3, "cue": 80}


def clean_text(text: str, limit: int) -> str:
    """Model text ends up in another app: drop markup, collapse whitespace, cap the length."""
    text = re.sub(r"<[^>]*>", "", str(text))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rstrip()


def clean_paragraphs(paragraphs: list[str]) -> list[str]:
    """Drop empty paragraphs first, then keep at most the allowed number."""
    cleaned = [clean_text(p, LIMITS["paragraph"]) for p in paragraphs]
    return [p for p in cleaned if p][: LIMITS["paragraphs"]]


class MoveItem(BaseModel):
    id: str
    move: str
    type: Literal["reps", "seconds"]
    value: int
    note: str | None = None
    section: Literal["warmup", "cooldown"] | None = None  # omitted for the main block


class RestItem(BaseModel):
    rest: int
    section: Literal["warmup", "cooldown"] | None = None


class Workout(BaseModel):
    title: str
    description: str
    paragraphs: list[str]
    items: list[MoveItem | RestItem]


class WorkoutDocument(BaseModel):
    workouts: list[Workout]
    meta: dict | None = None


def _note(item: Item, side: str | None) -> str | None:
    parts = []
    if item.cue:
        parts.append(item.cue if item.cue[-1] in ".!?" else item.cue + ".")
    if side:
        parts.append(f"{side} side.")
    if item.reps is not None or item.tempo_s is not None:
        parts.append(f"About {item.tempo_s or DEFAULT_TEMPO_S:g} s per rep.")
    return " ".join(parts) or None


def expand(plan: list[Item]) -> tuple[list[dict], float]:
    """One item per set (and per side for one-sided moves), with rests between. Also returns total seconds."""
    facts = prescription.facts()
    items: list[dict] = []
    total = 0.0
    for index, item in enumerate(plan):
        exercise = facts[item.exercise_id]
        sides = ("left", "right") if exercise.get("is_unilateral") else (None,)
        section = None if item.section == "main" else item.section

        def rest(seconds: int) -> dict:
            return {"rest": seconds, **({"section": section} if section else {})}

        for set_number in range(item.sets):
            for side_number, side in enumerate(sides):
                kind, value = ("reps", item.reps) if item.reps is not None else ("seconds", item.seconds)
                entry = {"id": item.exercise_id, "move": exercise["name_en"], "type": kind, "value": value}
                note = _note(item, side.capitalize() if side else None)
                if note:
                    entry["note"] = note
                if section:
                    entry["section"] = section
                items.append(entry)
                total += item.reps * (item.tempo_s or DEFAULT_TEMPO_S) if item.reps is not None else item.seconds
                if side_number < len(sides) - 1:
                    items.append(rest(SWITCH_S))
                    total += SWITCH_S
            if set_number < item.sets - 1:
                items.append(rest(item.rest_s))
                total += item.rest_s
        if index < len(plan) - 1:
            items.append(rest(item.transition_s))
            total += item.transition_s
    return items, total


def build_document(title: str, description: str, paragraphs: list[str], plan: list[Item], meta: dict) -> dict:
    items, _ = expand(plan)
    document = {
        "workouts": [
            {
                "title": clean_text(title, LIMITS["title"]) or "Workout",
                "description": clean_text(description, LIMITS["description"]),
                "paragraphs": clean_paragraphs(paragraphs),
                "items": items,
            }
        ],
        "meta": meta,
    }
    return WorkoutDocument.model_validate(document).model_dump(exclude_none=True)
