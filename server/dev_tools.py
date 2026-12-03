"""Dev helpers for trying the server against your real Firebase project (uses a throwaway test user).

  uv run python -m server.dev_tools seed-profile      write profiles/<test uid> (synthetic data)
  uv run python -m server.dev_tools token             print an ID token for the test user (valid about 1 hour)

Needs FIREBASE_SERVICE_ACCOUNT_PATH and FIREBASE_WEB_API_KEY (the web app's public apiKey from RipRep's config).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from urllib.request import Request, urlopen

from firebase_admin import auth, firestore

from .firebase import _app

TEST_UID = "exerciseai-dev-test"
PROFILE = {
    "weight_kg": 72.0, "experience": "beginner", "equipment": ["dumbbell"],
    "injuries": [{"area": "knee", "level": "go_easy"}], "goals": ["general_fitness"], "test_results": {},
}


def seed_profile() -> None:
    db = firestore.client(_app())
    db.collection("aiProfiles").document(TEST_UID).set(PROFILE)
    db.collection("birthDates").document(TEST_UID).set({"year": date.today().year - 30, "month": 1, "day": 1})
    print(f"wrote aiProfiles/{TEST_UID} and birthDates/{TEST_UID} (synthetic, age 30)")


def id_token() -> str:
    custom = auth.create_custom_token(TEST_UID, app=_app()).decode("ascii")
    key = os.environ["FIREBASE_WEB_API_KEY"]
    request = Request(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key={key}",
        data=json.dumps({"token": custom, "returnSecureToken": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)["idToken"]


if __name__ == "__main__":
    {"seed-profile": seed_profile, "token": lambda: print(id_token())}[sys.argv[1]]()
