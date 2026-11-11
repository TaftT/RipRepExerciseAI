"""Export a validated plan as the workout app's JSON: one item per move and per set, rests as their own items.

The model writes only the text fields (title, description, paragraphs, cues). Everything else,
including every number, is produced here from the validated plan.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel

from . import corpus, prescription
from .prescription import DEFAULT_TEMPO_S, SWITCH_S, Item

SIMILAR = 0.75  # a cue this similar to one of the move's own tips is treated as a repeat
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


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


def _own_cue(item: Item, exercise: dict) -> str:
    """Keep a cue only if it adds something: drop it when it repeats the move's own tips or instructions."""
    cue = item.cue.strip()
    if not cue:
        return ""
    wanted = _norm(cue)
    for known in corpus.as_list(exercise.get("tips_en")) + corpus.as_list(exercise.get("instructions_en")):
        other = _norm(known)
        if other and (wanted in other or other in wanted or SequenceMatcher(None, wanted, other).ratio() >= SIMILAR):
            return ""
    return cue


def _note(item: Item, exercise: dict, side: str | None) -> str | None:
    """A note appears only for a user-specific cue, the side of a one-sided move, or a non-default rep time."""
    parts = []
    cue = _own_cue(item, exercise)
    if cue:
        parts.append(cue if cue[-1] in ".!?" else cue + ".")
    if side:
        parts.append(f"{side} side.")
    tempo = item.tempo_s or DEFAULT_TEMPO_S
    if (item.reps is not None or item.tempo_s is not None) and tempo != DEFAULT_TEMPO_S:
        parts.append(f"About {tempo:g} s per rep.")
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
                note = _note(item, exercise, side.capitalize() if side else None)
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


def info_paragraphs(meta: dict) -> list[str]:
    """Facts the app should show to the user, written by code from the validated plan, never by the model."""
    paragraphs = []
    if "estimated_kcal" in meta:
        paragraphs.append(f"Estimated calories: about {meta['estimated_kcal']} kcal (an estimate from MET values and active time only).")
    if meta.get("requested_minutes"):
        took = f" This plan takes about {meta['total_minutes']:g} minutes including rests." if "total_minutes" in meta else ""
        paragraphs.append(f"Requested time: {meta['requested_minutes']} minutes.{took}")
    if meta.get("notes"):
        paragraphs.append(" ".join(meta["notes"]))
    for key in ("disclaimer", "attribution"):
        if meta.get(key):
            paragraphs.append(meta[key])
    return paragraphs


def build_document(title: str, description: str, paragraphs: list[str], plan: list[Item], meta: dict) -> dict:
    items, _ = expand(plan)
    document = {
        "workouts": [
            {
                "title": clean_text(title, LIMITS["title"]) or "Workout",
                "description": clean_text(description, LIMITS["description"]),
                "paragraphs": clean_paragraphs(paragraphs) + info_paragraphs(meta),
                "items": items,
            }
        ],
        "meta": meta,
    }
    return WorkoutDocument.model_validate(document).model_dump(exclude_none=True)
