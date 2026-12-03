"""Firebase Admin setup, ID-token checks, and the Firestore profile store."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache

import firebase_admin
from dotenv import load_dotenv
from firebase_admin import auth, credentials, firestore

from exerciseai.profile import Profile

load_dotenv()


@lru_cache(maxsize=1)
def _app() -> firebase_admin.App:
    path = os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH", "").strip()
    if not path:
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_PATH is not set (path to the service-account key, kept outside the repo)")
    return firebase_admin.initialize_app(credentials.Certificate(path))


def verify_token(token: str) -> str:
    """The Firebase uid for a valid ID token; raises ValueError for anything else."""
    try:
        return auth.verify_id_token(token, app=_app())["uid"]
    except Exception as error:  # expired, forged, revoked, wrong project: all the same to the caller
        raise ValueError("invalid token") from error


def agent_user_id(uid: str) -> str:
    """Firebase uids are mixed case; the agent's stores want [a-z0-9_-]{1,40}. A hash keeps users apart and uids out of files."""
    return "u-" + hashlib.sha256(uid.encode("utf-8")).hexdigest()[:32]


def load_profile(uid: str) -> Profile | None:
    """The profile at profiles/{uid}, or None if the user has not filled it in or it is not valid."""
    snapshot = firestore.client(_app()).collection("profiles").document(uid).get()
    if not snapshot.exists:
        return None
    data = {k: v for k, v in snapshot.to_dict().items() if k in Profile.model_fields and k != "user_id"}
    try:
        return Profile(user_id=agent_user_id(uid), **data)
    except ValueError:
        return None
