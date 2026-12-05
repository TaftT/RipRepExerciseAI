"""Firebase Admin setup, ID-token checks, and the Firestore profile store."""

from __future__ import annotations

import hashlib
import os
from datetime import date
from functools import lru_cache

import firebase_admin
from dotenv import load_dotenv
from firebase_admin import auth, credentials, firestore

from exerciseai.profile import Profile

from .errors import ProfileProblem

load_dotenv()


@lru_cache(maxsize=1)
def _app() -> firebase_admin.App:
    path = os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH", "").strip()
    if not path and os.getenv("K_SERVICE"):  # on Cloud Run: use the service's own identity, no key file
        return firebase_admin.initialize_app(credentials.ApplicationDefault())
    if not path:
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_PATH is not set (path to the service-account key, kept outside the repo)")
    return firebase_admin.initialize_app(credentials.Certificate(path))


def db():
    return firestore.client(_app())


def verify_token(token: str) -> str:
    """The Firebase uid for a valid ID token; raises ValueError for anything else."""
    try:
        return auth.verify_id_token(token, app=_app())["uid"]
    except Exception as error:  # expired, forged, revoked, wrong project: all the same to the caller
        raise ValueError("invalid token") from error


def agent_user_id(uid: str) -> str:
    """Firebase uids are mixed case; the agent's stores want [a-z0-9_-]{1,40}. A hash keeps users apart and uids out of files."""
    return "u-" + hashlib.sha256(uid.encode("utf-8")).hexdigest()[:32]


def age_on(year: int, month: int, day: int, today: date) -> int:
    """Whole years old on `today`."""
    return today.year - year - ((today.month, today.day) < (month, day))


def goal_words(goals: list[str]) -> list[str]:
    """Goal ids such as lose_weight, written as words for the planner."""
    return [str(g).replace("_", " ") for g in goals]


def load_profile(uid: str, today: date | None = None) -> Profile:
    """The fitness profile at aiProfiles/{uid}, with the age worked out from the birth date confirmed on the Account page."""
    db = firestore.client(_app())
    snapshot = db.collection("aiProfiles").document(uid).get()
    if not snapshot.exists:
        raise ProfileProblem("Fill in your fitness profile first.")
    birth = db.collection("birthDates").document(uid).get()
    if not birth.exists:
        raise ProfileProblem("Confirm your birth date on the Account page first.")
    try:
        born = birth.to_dict()
        age = age_on(int(born["year"]), int(born["month"]), int(born["day"]), today or date.today())
        stored = snapshot.to_dict()
        data = {
            "weight_kg": stored["weightKg"], "experience": stored["experience"],
            "equipment": stored["equipment"], "goals": goal_words(stored["goals"]),
            "injuries": [{"area": area, "level": level} for area, level in stored["injuries"].items()],
        }
        return Profile(user_id=agent_user_id(uid), age=age, **data)
    except (KeyError, TypeError, ValueError):
        raise ProfileProblem("Your fitness profile or birth date could not be read. Please check both and save again.") from None
