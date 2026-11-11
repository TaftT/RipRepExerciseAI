"""Download the RepDB free-tier exercise JSON into data/raw/ (gitignored, license term 3)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

from exerciseai.corpus import SOURCE_COMMIT as COMMIT
BASE_URL = f"https://raw.githubusercontent.com/RepDB/exercise-dataset/{COMMIT}"
FILES = ["exercises.json", "LICENSE-DATA.md"]
EXPECTED_SHA256 = {
    "exercises.json": "ecaeece74163382d74d0082639cee83b466dec5c3e2430efaf327e3dd5357443",
    "LICENSE-DATA.md": "ef3dc963ae8f7640fc1f816664933c639a6170b021ae3c7976210810cbea1c12",
}
OUT_DIR = Path(__file__).resolve().parent / "data" / "raw"


def fetch(name: str) -> bytes:
    with urlopen(f"{BASE_URL}/{name}", timeout=60) as response:
        return response.read()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        data = fetch(name)
        digest = hashlib.sha256(data).hexdigest()
        expected = EXPECTED_SHA256.get(name)
        if expected and digest != expected:
            raise RuntimeError(f"{name}: expected sha256 {expected}, got {digest}")
        (OUT_DIR / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes sha256={digest}")

    payload = json.loads((OUT_DIR / "exercises.json").read_text(encoding="utf-8"))
    exercises = payload["exercises"]
    if payload.get("count") != len(exercises):
        raise RuntimeError("count field does not match number of exercises")
    if any("id" not in item for item in exercises):
        raise RuntimeError("every exercise needs an id")
    print(f"exercises: {len(exercises)}  with met: {sum('met' in e for e in exercises)}")
    print(f"commit: {COMMIT}")


if __name__ == "__main__":
    main()
