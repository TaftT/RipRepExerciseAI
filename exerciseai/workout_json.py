"""Export a validated plan as the workout app's JSON: one item per move and per set, rests as their own items.

The model writes only the text fields (title, description, paragraphs, cues). Everything else,
including every number, is produced here from the validated plan.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel

from . import corpus, moves, prescription
from .prescription import DEFAULT_TEMPO_S, SWITCH_S, Item

CIRCUIT_MAX = 5  # most moves in one circuit; a longer run of equal-set moves is split into balanced circuits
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
    imageUrl: str | None = None  # RepDB's picture of the move; omitted when it has none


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


def _eligible(item: Item) -> bool:
    return item.section == "main" and item.sets >= 2


def _chunks(run: list[int]) -> list[list[int]]:
    parts = -(-len(run) // CIRCUIT_MAX)
    base, extra = divmod(len(run), parts)
    chunks, start = [], 0
    for n in range(parts):
        size = base + (1 if n < extra else 0)
        chunks.append(run[start : start + size])
        start += size
    return chunks


def arrange(plan: list[Item], arrangement: str | None = None) -> list[list[int]]:
    """Which items share an order. Only adjacent main items with the same number of sets (2 or more) can be grouped.

    A group is done round by round: one set of each move, then the next round. arrangement: "straight" groups nothing,
    "superset" pairs neighbours, "circuit" groups the whole run, None lets code choose (3 or more moves: circuit, 2: superset).
    """
    runs: list[list[int]] = []
    for index, item in enumerate(plan):
        last = plan[runs[-1][-1]] if runs else None
        if runs and _eligible(item) and _eligible(last) and last.sets == item.sets:
            runs[-1].append(index)
        else:
            runs.append([index])
    groups: list[list[int]] = []
    for run in runs:
        if len(run) == 1 or arrangement == "straight":
            groups += [[i] for i in run]
        elif arrangement == "superset":
            groups += [run[k : k + 2] for k in range(0, len(run), 2)]
        elif arrangement == "circuit" or len(run) >= 3:
            groups += _chunks(run)
        else:
            groups.append(run)
    return groups


def order_note(plan: list[Item], arrangement: str | None = None) -> str:
    facts = prescription.facts()
    parts = []
    for group in arrange(plan, arrangement):
        if len(group) > 1:
            names = [facts[plan[i].exercise_id]["name_en"] for i in group]
            kind = "superset of" if len(group) == 2 else "circuit of"
            parts.append(f"{kind} {', '.join(names)}, {plan[group[0]].sets} rounds")
    return f"Order: {'; '.join(parts)}." if parts else ""


def expand(plan: list[Item], arrangement: str | None = None) -> tuple[list[dict], float]:
    """One item per set (and per side for one-sided moves), with rests between. Also returns total seconds.

    The pause after a set is that move's rest, or its transition after its last set, so the total time is the same
    for every arrangement.
    """
    facts = prescription.facts()
    slots = [
        (index, set_number)
        for group in arrange(plan, arrangement)
        for set_number in range(plan[group[0]].sets)
        for index in group
    ]
    items: list[dict] = []
    total = 0.0
    for position, (index, set_number) in enumerate(slots):
        item = plan[index]
        exercise = facts[item.exercise_id]
        sides = ("left", "right") if exercise.get("is_unilateral") else (None,)
        section = None if item.section == "main" else item.section

        def rest(seconds: int) -> dict:
            return {"rest": seconds, **({"section": section} if section else {})}

        for side_number, side in enumerate(sides):
            kind, value = ("reps", item.reps) if item.reps is not None else ("seconds", item.seconds)
            entry = {"id": item.exercise_id, "move": exercise["name_en"], "type": kind, "value": value}
            note = _note(item, exercise, side.capitalize() if side else None)
            if note:
                entry["note"] = note
            picture = moves.image_url(exercise)
            if picture:
                entry["imageUrl"] = picture
            if section:
                entry["section"] = section
            items.append(entry)
            total += item.reps * (item.tempo_s or DEFAULT_TEMPO_S) if item.reps is not None else item.seconds
            if side_number < len(sides) - 1:
                items.append(rest(SWITCH_S))
                total += SWITCH_S
        if position < len(slots) - 1:
            seconds = item.rest_s if set_number < item.sets - 1 else item.transition_s
            items.append(rest(seconds))
            total += seconds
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
    if meta.get("order"):
        paragraphs.append(meta["order"])
    for key in ("disclaimer", "attribution"):
        if meta.get(key):
            paragraphs.append(meta[key])
    return paragraphs


def build_document(title: str, description: str, paragraphs: list[str], plan: list[Item], meta: dict,
                   arrangement: str | None = None) -> dict:
    items, _ = expand(plan, arrangement)
    order = order_note(plan, arrangement)
    meta = {**meta, "order": order} if order else meta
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
