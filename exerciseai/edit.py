"""Edit a workout the user is looking at.

The model never rewrites the workout. It reads the numbered steps and proposes a short list of operations;
this module applies them with code. Steps no operation touches come back exactly as they were sent, so the
user's own moves, notes and amounts cannot be lost, and every new or changed move is checked here.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from typing import Annotated, Callable, Literal, Union

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from . import moves
from .ability import resolve_exercise
from .workout_json import LIMITS, clean_text

MAX_STEPS = 100
REPS_RANGE = (3, 30)  # the lowest easy band to the cap when the user asks for harder
SECONDS_RANGE = (15, 120)
DEFAULT_REST_S = 30

CheckExercise = Callable[[str], str | None]  # a reason the exercise is not allowed for this user, or None


class Remove(BaseModel):
    op: Literal["remove"]
    step: str


class Replace(BaseModel):
    op: Literal["replace"]
    step: str
    exercise_id: str
    type: Literal["reps", "seconds"]
    value: int


class Add(BaseModel):
    op: Literal["add"]
    after: str | None = None  # a step id; none puts the move first
    exercise_id: str
    type: Literal["reps", "seconds"]
    value: int
    section: Literal["warmup", "main", "cooldown"] | None = None  # none: the section of the step it follows


class SetAmount(BaseModel):
    op: Literal["set_amount"]
    step: str
    type: Literal["reps", "seconds"]
    value: int


class SetSection(BaseModel):
    op: Literal["set_section"]
    step: str
    section: Literal["warmup", "main", "cooldown"]


class SetText(BaseModel):
    op: Literal["set_text"]
    title: str | None = None
    description: str | None = None


Operation = Annotated[Union[Remove, Replace, Add, SetAmount, SetSection, SetText], Field(discriminator="op")]
_OPERATION = TypeAdapter(Operation)


@dataclass
class Draft:
    """The workout as the editor holds it. Each item has an `id`; a move has `move`, `type`, `value`, a rest has `rest`."""

    title: str
    description: str
    paragraphs: list[str]
    items: list[dict]


@dataclass
class EditResult:
    draft: Draft
    changes: list[str] = field(default_factory=list)  # one plain sentence per applied operation
    problems: list[str] = field(default_factory=list)  # operations that were refused, with the reason

    @property
    def changed(self) -> bool:
        return bool(self.changes)


MAX_ITEMS = 200  # moves and rests together
DEFAULT_REP_SECONDS = 4  # the app's default time per rep, used only for the length estimate


def draft_from_json(data: object) -> Draft:
    """Check the workout the editor sent. Raises ValueError with a sentence that is safe to show the person."""
    if not isinstance(data, dict):
        raise ValueError("The workout to change is missing.")
    title, description, paragraphs, items = (data.get(k) for k in ("title", "description", "paragraphs", "items"))
    description = description if description is not None else ""
    if not isinstance(title, str) or not isinstance(description, str):
        raise ValueError("The workout needs a title.")
    paragraphs = paragraphs if paragraphs is not None else []
    if not isinstance(paragraphs, list) or not all(isinstance(p, str) for p in paragraphs) or len(paragraphs) > 20:
        raise ValueError("The workout's paragraphs are not valid.")
    if not isinstance(items, list) or not items:
        raise ValueError("The workout has no steps to change. Ask for a new workout instead.")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"The workout has too many steps (the limit is {MAX_ITEMS}).")
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not 0 < len(item["id"]) <= 64:
            raise ValueError("Every step needs an id.")
        if item["id"] in seen:
            raise ValueError("Two steps have the same id.")
        seen.add(item["id"])
        if is_rest(item):
            if isinstance(item["rest"], bool) or not isinstance(item["rest"], int) or not 0 <= item["rest"] <= 3600:
                raise ValueError("A rest is not valid.")
        elif not isinstance(item.get("move"), str) or not 0 < len(item["move"]) <= 120:
            raise ValueError("Every step needs a move name.")
        elif not isinstance(item.get("value"), (int, float)) or isinstance(item.get("value"), bool):
            raise ValueError("Every move needs an amount.")
    if all(is_rest(item) for item in items):
        raise ValueError("The workout has no moves to change.")
    return Draft(title.strip(), (description or "").strip(), list(paragraphs), copy.deepcopy(items))


def draft_to_json(draft: Draft) -> dict:
    return {"title": draft.title, "description": draft.description, "paragraphs": draft.paragraphs, "items": draft.items}


def estimate_minutes(items: list[dict]) -> float:
    """A rough length: reps at 4 s each, timed moves and rests as written. Moves with another amount type count as 0."""
    seconds = 0.0
    for item in items:
        if is_rest(item):
            seconds += item["rest"]
        elif item.get("type") == "reps":
            seconds += item["value"] * DEFAULT_REP_SECONDS
        elif item.get("type") == "seconds":
            seconds += item["value"]
    return round(seconds / 60, 1)


def parse_operations(text: str) -> tuple[list[Operation], list[str]]:
    """Read the model's reply: {"operations": [...]}. A bad operation is reported and skipped, not fatal."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return [], ["the reply was not a JSON object"]
    try:
        raw = json.loads(text[start : end + 1]).get("operations")
    except (ValueError, AttributeError):
        return [], ["the reply was not valid JSON"]
    if not isinstance(raw, list):
        return [], ['the reply needs an "operations" list']
    operations, problems = [], []
    for number, entry in enumerate(raw, 1):
        try:
            operations.append(_OPERATION.validate_python(entry))
        except ValidationError as error:
            problems.append(f"operation {number} is not valid: {str(error.errors()[0]['msg'])[:120]}")
    return operations, problems


def is_rest(item: dict) -> bool:
    return "rest" in item


def is_locked(item: dict, exercises: dict[str, dict]) -> bool:
    """A move the model may not rewrite: the person's own move, a linked step, or any amount type other than reps and seconds."""
    if is_rest(item):
        return False
    if item.get("locked") or item.get("type") not in ("reps", "seconds"):
        return True
    return resolve_exercise(str(item.get("move", "")), list(exercises.values())) is None


def amount_problem(kind: str, value: int) -> str | None:
    low, high = REPS_RANGE if kind == "reps" else SECONDS_RANGE
    if not low <= value <= high:
        return f"{value} {kind} is outside the allowed range of {low} to {high}"
    return None


def blocked_steps(draft: Draft, exercises: dict[str, dict], check: CheckExercise) -> list[tuple[str, str]]:
    """Moves already in the workout that the user's current limits do not allow, as (step id, reason)."""
    found = []
    for item in draft.items:
        if is_rest(item) or is_locked(item, exercises):
            continue
        exercise_id = resolve_exercise(item["move"], list(exercises.values()))
        reason = check(exercise_id) if exercise_id else None
        if reason:
            found.append((item["id"], reason))
    return found


def apply_operations(
    draft: Draft, operations: list[Operation], exercises: dict[str, dict], check: CheckExercise
) -> EditResult:
    """Apply the operations in order to a copy of the draft. A refused operation changes nothing and is reported."""
    result = EditResult(draft=Draft(draft.title, draft.description, list(draft.paragraphs), copy.deepcopy(draft.items)))
    items = result.draft.items
    used_ids = {item["id"] for item in items}
    counter = 0

    def new_id() -> str:
        nonlocal counter
        counter += 1
        while f"new-{counter}" in used_ids:
            counter += 1
        used_ids.add(f"new-{counter}")
        return f"new-{counter}"

    def find(step: str) -> int | None:
        return next((i for i, item in enumerate(items) if item["id"] == step), None)

    def usable(step: str, what: str) -> int | str:
        index = find(step)
        if index is None:
            return f"{what}: there is no step {step}"
        if is_rest(items[index]):
            return f"{what}: step {step} is a rest, not a move"
        if is_locked(items[index], exercises):
            return f"{what}: step {step} is the person's own move and cannot be changed"
        return index

    def new_move(exercise_id: str, kind: str, value: int, section: str | None, what: str) -> dict | str:
        exercise = exercises.get(exercise_id)
        if exercise is None:
            return f"{what}: {exercise_id} is not an exercise I can use"
        reason = check(exercise_id)
        if reason:
            return f"{what}: {exercise['name_en']} is not available for this user, it {reason}"
        if exercise.get("force_type") == "static" and kind == "reps":
            return f"{what}: {exercise['name_en']} is a hold, so it needs seconds"
        bad = amount_problem(kind, value)
        if bad:
            return f"{what}: {bad}"
        step = {"id": new_id(), "move": exercise["name_en"], "type": kind, "value": value}
        picture = moves.image_url(exercise)
        if picture:
            step["imageUrl"] = picture
        if section and section != "main":
            step["section"] = section
        return step

    def rest_like(index: int) -> int:
        """The length of the rest after a step, else the nearest rest in the workout, else a default."""
        nearby = [items[index + 1]] if index + 1 < len(items) else []
        for item in nearby + items:
            if is_rest(item):
                return item["rest"]
        return DEFAULT_REST_S

    def move_count() -> int:
        return sum(not is_rest(item) for item in items)

    for operation in operations:
        if isinstance(operation, SetText):
            if operation.title is not None:
                title = clean_text(operation.title, LIMITS["title"])
                if title:
                    result.draft.title = title
                    result.changes.append(f"Renamed the workout to “{title}”.")
            if operation.description is not None:
                result.draft.description = clean_text(operation.description, LIMITS["description"])
                result.changes.append("Changed the description.")
            continue

        if isinstance(operation, Remove):
            index = find(operation.step)
            if index is None:
                result.problems.append(f"remove: there is no step {operation.step}")
                continue
            if is_rest(items[index]):
                result.problems.append(f"remove: step {operation.step} is a rest, not a move")
                continue
            if move_count() <= 1:
                result.problems.append("remove: a workout needs at least one move")
                continue
            name = items[index]["move"]
            if index + 1 < len(items) and is_rest(items[index + 1]):
                del items[index : index + 2]
            elif index > 0 and is_rest(items[index - 1]):
                del items[index - 1 : index + 1]
            else:
                del items[index]
            result.changes.append(f"Removed {name}.")
            continue

        if isinstance(operation, Replace):
            index = usable(operation.step, "replace")
            if isinstance(index, str):
                result.problems.append(index)
                continue
            section = items[index].get("section")
            step = new_move(operation.exercise_id, operation.type, operation.value, section, "replace")
            if isinstance(step, str):
                result.problems.append(step)
                continue
            old = items[index]["move"]
            items[index] = step
            result.changes.append(f"Replaced {old} with {step['move']}.")
            continue

        if isinstance(operation, Add):
            anchor = None
            if operation.after is not None:
                anchor = find(operation.after)
                if anchor is None:
                    result.problems.append(f"add: there is no step {operation.after}")
                    continue
                if is_rest(items[anchor]):
                    result.problems.append(f"add: step {operation.after} is a rest; add after a move")
                    continue
            if move_count() + 1 > MAX_STEPS:
                result.problems.append(f"add: a workout can have at most {MAX_STEPS} steps")
                continue
            section = operation.section or (items[anchor].get("section") if anchor is not None else None)
            step = new_move(operation.exercise_id, operation.type, operation.value, section, "add")
            if isinstance(step, str):
                result.problems.append(step)
                continue
            seconds = rest_like(anchor if anchor is not None else -1) if items else DEFAULT_REST_S
            rest = {"id": new_id(), "rest": seconds, **({"section": step["section"]} if "section" in step else {})}
            if anchor is None:
                items[0:0] = [step, rest] if items else [step]
            elif anchor + 1 < len(items) and is_rest(items[anchor + 1]):
                items[anchor + 2 : anchor + 2] = [step, rest]
            else:
                items[anchor + 1 : anchor + 1] = [rest, step]
            result.changes.append(f"Added {step['move']}.")
            continue

        if isinstance(operation, SetAmount):
            index = usable(operation.step, "set_amount")
            if isinstance(index, str):
                result.problems.append(index)
                continue
            exercise_id = resolve_exercise(items[index]["move"], list(exercises.values()))
            if exercises[exercise_id].get("force_type") == "static" and operation.type == "reps":
                result.problems.append(f"set_amount: {items[index]['move']} is a hold, so it needs seconds")
                continue
            bad = amount_problem(operation.type, operation.value)
            if bad:
                result.problems.append(f"set_amount: {bad}")
                continue
            items[index]["type"], items[index]["value"] = operation.type, operation.value
            result.changes.append(f"Set {items[index]['move']} to {operation.value} {operation.type}.")
            continue

        if isinstance(operation, SetSection):
            index = usable(operation.step, "set_section")
            if isinstance(index, str):
                result.problems.append(index)
                continue
            if operation.section == "main":
                items[index].pop("section", None)
            else:
                items[index]["section"] = operation.section
            result.changes.append(f"Moved {items[index]['move']} to the {operation.section.replace('warmup', 'warm-up').replace('cooldown', 'cool-down')}.")
    return result
