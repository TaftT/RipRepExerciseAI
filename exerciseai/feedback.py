"""Where reports about what a user can do are kept. The agent only sees the FeedbackStore interface.

The first implementation writes one JSON file per user under state/feedback/ (gitignored). A database-backed
store can replace it later without changing the agent.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from .ability import SIGNALS, Record

STATE_DIR = Path(__file__).resolve().parent.parent / "state" / "feedback"
MAX_RECORDS = 200  # per user: the newest reports are what matters, and the file must stay small


@dataclass(frozen=True)
class PlanEntry:
    """One exercise of the last workout given to a user: what was prescribed."""

    exercise_id: str
    sets: int
    reps: int | None = None
    seconds: int | None = None


class FeedbackStore(Protocol):
    def history(self, user_id: str) -> list[Record]: ...

    def add(self, user_id: str, records: list[Record]) -> None: ...

    def last_plan(self, user_id: str) -> list[PlanEntry]: ...

    def save_plan(self, user_id: str, entries: list[PlanEntry]) -> None: ...


def _check_user_id(user_id: str) -> None:
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", user_id):
        raise ValueError("user id may only contain lowercase letters, digits, - and _")


def stamped(records: list[Record]) -> list[Record]:
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    return [r if r.at else Record(r.exercise_id, r.signal, r.value, now) for r in records]


def parse_records(raw: object) -> list[Record]:
    """Records from stored data; anything damaged or unknown is skipped, so bad data is simply no history."""
    records = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("signal") in SIGNALS and isinstance(item.get("exercise_id"), str):
            value = item.get("value")
            records.append(Record(item["exercise_id"], item["signal"],
                                  float(value) if isinstance(value, (int, float)) else None, str(item.get("at", ""))))
    return records


def parse_plan(raw: object) -> list[PlanEntry]:
    entries = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("exercise_id"), str) and isinstance(item.get("sets"), int):
            reps, seconds = item.get("reps"), item.get("seconds")
            entries.append(PlanEntry(item["exercise_id"], item["sets"],
                                     reps if isinstance(reps, int) else None, seconds if isinstance(seconds, int) else None))
    return entries


class MemoryFeedbackStore:
    """Keeps reports in memory: for tests and evaluation runs, so they never touch a real user's file."""

    def __init__(self) -> None:
        self._data: dict[str, list[Record]] = {}
        self._plans: dict[str, list[PlanEntry]] = {}

    def history(self, user_id: str) -> list[Record]:
        _check_user_id(user_id)
        return list(self._data.get(user_id, []))

    def add(self, user_id: str, records: list[Record]) -> None:
        _check_user_id(user_id)
        self._data[user_id] = (self._data.get(user_id, []) + stamped(records))[-MAX_RECORDS:]

    def last_plan(self, user_id: str) -> list[PlanEntry]:
        _check_user_id(user_id)
        return list(self._plans.get(user_id, []))

    def save_plan(self, user_id: str, entries: list[PlanEntry]) -> None:
        _check_user_id(user_id)
        self._plans[user_id] = list(entries)


class JsonFileFeedbackStore:
    def __init__(self, directory: Path = STATE_DIR) -> None:
        self.directory = Path(directory)

    def _path(self, user_id: str) -> Path:
        _check_user_id(user_id)
        return self.directory / f"{user_id}.json"

    def history(self, user_id: str) -> list[Record]:
        path = self._path(user_id)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return []  # a damaged file must not stop a workout request; it is simply no history
        return parse_records(raw)

    def add(self, user_id: str, records: list[Record]) -> None:
        path = self._path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        merged = (self.history(user_id) + stamped(records))[-MAX_RECORDS:]
        handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump([asdict(r) for r in merged], file, indent=1)
            os.replace(temp, path)  # the file is either the old version or the new one, never half written
        except BaseException:
            if os.path.exists(temp):
                os.unlink(temp)
            raise

    def _plan_path(self, user_id: str) -> Path:
        _check_user_id(user_id)
        return self.directory / f"{user_id}.plan.json"

    def last_plan(self, user_id: str) -> list[PlanEntry]:
        path = self._plan_path(user_id)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return []
        return parse_plan(raw)

    def save_plan(self, user_id: str, entries: list[PlanEntry]) -> None:
        path = self._plan_path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump([asdict(e) for e in entries], file, indent=1)
            os.replace(temp, path)
        except BaseException:
            if os.path.exists(temp):
                os.unlink(temp)
            raise
