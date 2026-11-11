"""Synthetic user profiles stored as JSON. Never put real personal or health data here."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PROFILE_DIR = Path(__file__).resolve().parent.parent / "data" / "profiles"
AGE_RANGE = (18, 64)  # the project serves adults only


class ProfileInjury(BaseModel):
    area: str
    level: Literal["go_easy", "avoid"]


class Profile(BaseModel):
    user_id: str
    age: int = Field(ge=0, le=120)
    weight_kg: float = Field(gt=20, lt=400)
    experience: Literal["beginner", "intermediate", "advanced"] = "beginner"
    equipment: list[str] = []
    injuries: list[ProfileInjury] = []
    goals: list[str] = []
    test_results: dict[str, float] = {}

    def in_age_range(self) -> bool:
        return AGE_RANGE[0] <= self.age <= AGE_RANGE[1]


def load_profile(user_id: str) -> Profile:
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", user_id):
        raise ValueError("user id may only contain lowercase letters, digits, - and _")
    path = PROFILE_DIR / f"{user_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"no profile for {user_id!r}")
    return Profile.model_validate_json(path.read_text(encoding="utf-8"))
