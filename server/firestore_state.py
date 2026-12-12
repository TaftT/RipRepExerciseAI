"""State shared by every server instance, kept in Firestore (the Admin SDK bypasses the rules, which deny browsers).

aiUsage/{uid}: the daily count and a "busy until" time, so the limits hold across instances and restarts.
aiAgentState/{agent user id}: a user's ability reports and last workout, behind the FeedbackStore interface.
"""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Callable

from fastapi import HTTPException
from firebase_admin import firestore

from exerciseai.ability import Record
from exerciseai.feedback import MAX_RECORDS, PlanEntry, _check_user_id, parse_plan, parse_records, stamped

USAGE = "aiUsage"
STATE = "aiAgentState"
BUSY_SECONDS = 360  # a little longer than the longest request, so a crashed instance cannot lock a user out for long


def next_usage(doc: dict | None, now: float, daily_limit: int) -> dict:
    """The usage document after a request starts, or an HTTP 429 when the user is busy or over the daily cap."""
    day = int(now // 86400)
    doc = doc or {}
    count = doc.get("count", 0) if doc.get("day") == day else 0
    if doc.get("busy_until", 0) > now:
        raise HTTPException(429, "A workout is already being made for you. Please wait for it to finish.")
    if count >= daily_limit:
        raise HTTPException(429, f"Daily limit of {daily_limit} workouts reached. Try again tomorrow.")
    return {"day": day, "count": count + 1, "busy_until": now + BUSY_SECONDS}


def usage_of(doc: dict | None, now: float, daily_limit: int) -> dict:
    """Today's count from a usage document, in the shape `/api/usage` returns."""
    from .app import usage_report

    day = int(now // 86400)
    doc = doc or {}
    return usage_report(doc.get("count", 0) if doc.get("day") == day else 0, daily_limit, day)


class FirestoreLimiter:
    """Same start/finish interface as server.app.Limiter, but the counts live in Firestore."""

    def __init__(self, db, daily_limit: int, clock: Callable[[], float] = time.time) -> None:
        self.db, self.daily_limit, self.clock = db, daily_limit, clock

    def start(self, uid: str) -> None:
        ref = self.db.collection(USAGE).document(uid)

        @firestore.transactional
        def claim(transaction):
            snapshot = ref.get(transaction=transaction)
            transaction.set(ref, next_usage(snapshot.to_dict() if snapshot.exists else None, self.clock(), self.daily_limit))

        claim(self.db.transaction())

    def finish(self, uid: str) -> None:
        self.db.collection(USAGE).document(uid).set({"busy_until": 0}, merge=True)

    def usage(self, uid: str) -> dict:
        snapshot = self.db.collection(USAGE).document(uid).get()
        return usage_of(snapshot.to_dict() if snapshot.exists else None, self.clock(), self.daily_limit)


class FirestoreFeedbackStore:
    def __init__(self, db) -> None:
        self.db = db

    def _ref(self, user_id: str):
        _check_user_id(user_id)
        return self.db.collection(STATE).document(user_id)

    def _data(self, user_id: str) -> dict:
        snapshot = self._ref(user_id).get()
        return (snapshot.to_dict() or {}) if snapshot.exists else {}

    def history(self, user_id: str) -> list[Record]:
        return parse_records(self._data(user_id).get("records"))

    def add(self, user_id: str, records: list[Record]) -> None:
        merged = (self.history(user_id) + stamped(records))[-MAX_RECORDS:]
        self._ref(user_id).set({"records": [asdict(r) for r in merged]}, merge=True)

    def last_plan(self, user_id: str) -> list[PlanEntry]:
        return parse_plan(self._data(user_id).get("plan"))

    def save_plan(self, user_id: str, entries: list[PlanEntry]) -> None:
        self._ref(user_id).set({"plan": [asdict(e) for e in entries]}, merge=True)
