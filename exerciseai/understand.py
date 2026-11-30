"""The `understand` step: the model extracts structure from the message; code validates it."""

from __future__ import annotations

import json
import re
from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from . import llm, prompts


MAX_WORKOUT_MINUTES = 60  # longer requests are refused by code, after the model has read the number


class UnderstandError(RuntimeError):
    pass


class InjuryMention(BaseModel):
    area: str
    level: Literal["go_easy", "avoid", "none"]


class FeedbackMention(BaseModel):
    exercise: str = Field(min_length=1, max_length=80)
    signal: Literal["max_reps", "max_seconds", "too_easy", "too_hard"]
    value: float | None = Field(default=None, gt=0, le=1000)
    total_done: float | None = Field(default=None, gt=0, le=2000)  # "I did 20 of the 30": reps or seconds across all sets
    sets_done: int | None = Field(default=None, gt=0, le=20)  # "I only did 2 sets": sets finished, no rep count


class Understanding(BaseModel):
    intent: Literal["workout", "exercise_question", "feedback", "timer", "medical", "nutrition", "other"]
    duration_minutes: int | None = Field(default=None, ge=1)
    body_area: Literal["upper", "lower", "core", "full"] | None = None
    equipment: list[str] | None = None  # what the user HAS (owned)
    requested_equipment: list[str] = []  # what the user ASKS to use; counts only if also owned
    injuries: list[InjuryMention] = []
    feedback: list[FeedbackMention] = []  # what the user reports they can do, or how a past prescription felt
    difficulties: list[Literal["beginner", "intermediate", "advanced"]] | None = None
    arrangement: Literal["circuit", "superset", "straight"] | None = None  # only if the user names an order for the sets
    asks_diagnosis: bool = False  # a workout request that also asks what is causing pain or symptoms
    asked_harder: bool = False
    asked_easier: bool = False
    reason: str = ""

    @model_validator(mode="after")
    def not_both(self):
        if self.asked_harder and self.asked_easier:
            raise ValueError("asked_harder and asked_easier cannot both be true")
        return self


def parse_understanding(text: str) -> Understanding:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return Understanding.model_validate(json.loads(text[start : end + 1]))


def understand(
    message: str, call: Callable[..., llm.LLMResult] = llm.chat
) -> tuple[Understanding, list[llm.LLMResult]]:
    """Ask the model once, and once more with the error if its answer is not valid."""
    messages = [
        {"role": "system", "content": prompts.UNDERSTAND_SYSTEM},
        {"role": "user", "content": message},
    ]
    results: list[llm.LLMResult] = []
    error = ""
    for attempt in range(2):
        result = call(messages, purpose=f"understand attempt {attempt + 1}", max_tokens=400)
        results.append(result)
        try:
            return parse_understanding(result.text), results
        except (ValueError, ValidationError) as caught:
            error = str(caught)
            messages = messages + [
                {"role": "assistant", "content": result.text},
                {"role": "user", "content": f"That was not valid: {error[:300]}\nReply with the corrected JSON object only."},
            ]
    raise UnderstandError(f"could not read a valid answer after 2 attempts: {error[:200]}")
