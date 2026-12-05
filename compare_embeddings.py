"""Compare retrieval between the Golem embeddings (Chroma) and the Gemini embeddings (Atlas, exercises_gemini).

Run twice, because one process uses one embedding provider:
  EMBEDDING_PROVIDER=golem   uv run python compare_embeddings.py --save   (top 8 from Chroma -> file)
  EMBEDDING_PROVIDER=gemini  VECTOR_STORE=mongo uv run python compare_embeddings.py --compare
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from exerciseai import config, store, store_mongo
from exerciseai.filters import Injury, make_constraints

QUERIES = [
    "dumbbell shoulder press", "bodyweight core plank", "lower body strength", "hip mobility stretch",
    "pull-up back strength", "cardio jumping", "chest push-up variation", "glute bridge",
    "hamstring cool-down stretch", "kettlebell swing", "warm-up for full body", "single-leg balance",
]
CASES = {"no limits": make_constraints(), "knee avoid, bodyweight": make_constraints(equipment=[], injuries=[Injury("knee", "avoid")])}
FILE = Path(__file__).resolve().parent / "eval" / "runs" / "embedding-compare-golem.json"


def top8(provider_store, query, where):
    return [r["id"] for r in provider_store.search(query, 8, where)]


def main() -> None:
    if "--save" in sys.argv:
        assert config.EMBEDDING_PROVIDER == "golem"
        out = {f"{case}|{q}": top8(store, q, c[0].where()) for case, c in CASES.items() for q in QUERIES}
        FILE.write_text(json.dumps(out, indent=1))
        print(f"saved {len(out)} result lists to {FILE}")
        return
    assert config.EMBEDDING_PROVIDER == "gemini"
    golem = json.loads(FILE.read_text())
    overlaps, top1 = [], 0
    for case, c in CASES.items():
        where = c[0].where()
        for q in QUERIES:
            got, old = top8(store_mongo, q, where), golem[f"{case}|{q}"]
            overlap = len(set(got) & set(old))
            overlaps.append(overlap)
            top1 += got[0] == old[0]
            print(f"[{case}] {q}: overlap {overlap}/8, same top-1: {got[0] == old[0]}\n   gemini: {got[:4]}\n   golem:  {old[:4]}")
    print(f"\nmean overlap {sum(overlaps) / len(overlaps):.1f}/8; same top-1 {top1}/{len(overlaps)}")


if __name__ == "__main__":
    main()
