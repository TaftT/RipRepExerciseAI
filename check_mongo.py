"""Check that the Atlas store matches the Chroma store: same top results, and filters that agree with the Python mirror."""

from __future__ import annotations

from exerciseai import config, corpus, store, store_mongo
from exerciseai.filters import Injury, make_constraints

# Queries are the stored vectors of these exercises, so the check needs no embedding server.
QUERY_IDS = ["push-up", "90-90-hold", "kettlebell-swing", "plank", "single-arm-chest-supported-dumbbell-row"]
CASES = {
    "no limits": make_constraints(),
    "bodyweight only": make_constraints(equipment=[]),
    "dumbbell + lower": make_constraints(equipment=["dumbbell"], body_area="lower"),
    "knee avoid": make_constraints(equipment=[], injuries=[Injury("knee", "avoid")]),
    "knee go easy": make_constraints(equipment=[], injuries=[Injury("knee", "go_easy")]),
    "lower back avoid": make_constraints(injuries=[Injury("lower_back", "avoid")]),
    "shoulder avoid + upper": make_constraints(body_area="upper", injuries=[Injury("shoulder", "avoid")]),
    "arms go easy": make_constraints(injuries=[Injury("arms", "go_easy")]),
    "arms avoid": make_constraints(injuries=[Injury("arms", "avoid")]),
    "groin avoid": make_constraints(injuries=[Injury("groin", "avoid")]),
    "upper back go easy": make_constraints(injuries=[Injury("upper_back", "go_easy")]),
    "upper back avoid": make_constraints(injuries=[Injury("upper_back", "avoid")]),
    "hips go easy": make_constraints(injuries=[Injury("hips", "go_easy")]),
    "hips avoid + arms go easy": make_constraints(injuries=[Injury("hips", "avoid"), Injury("arms", "go_easy")]),
    "back go easy": make_constraints(injuries=[Injury("back", "go_easy")]),
    "back avoid": make_constraints(injuries=[Injury("back", "avoid")]),
    "bench, advanced": make_constraints(equipment=["bench", "barbell"], difficulties=("advanced",), experience="advanced"),
}


def main() -> None:
    store_mongo.ensure_index()
    exercises = {e["id"]: corpus.metadata(e) for e in corpus.load_exercises()}
    coll = store_mongo.collection()
    bad = 0
    for name, (constraints, _) in CASES.items():
        expected = {i for i, meta in exercises.items() if constraints.allows(meta)}
        where = constraints.where()
        stage = {"index": store_mongo.INDEX_NAME, "path": "embedding", "queryVector": coll.find_one({})["embedding"],
                 "limit": len(exercises), "exact": True}
        if where is not None:
            stage["filter"] = store_mongo.translate(where)
        got = {r["_id"] for r in coll.aggregate([{"$vectorSearch": stage}, {"$project": {"_id": 1}}])}
        ok = got == expected
        bad += not ok
        print(f"filter {'ok ' if ok else 'BAD'} {name}: mirror allows {len(expected)}, Atlas returned {len(got)}"
              + ("" if ok else f" (only mirror: {len(expected - got)}, only Atlas: {len(got - expected)})"))
    if config.EMBEDDING_PROVIDER != "golem":
        print("top-8 comparison with Chroma skipped: Chroma holds Golem vectors (use compare_embeddings.py)")
        print("ALL MATCH" if not bad else f"{bad} differences")
        return
    chroma = store.open_collection()
    for exercise_id in QUERY_IDS:
        record = coll.find_one({"_id": exercise_id})
        if record is None:
            print(f"skip: no exercise {exercise_id!r}")
            continue
        for name in ("no limits", "knee avoid"):
            where = CASES[name][0].where()
            a = chroma.query(query_embeddings=[record["embedding"]], n_results=8, where=where)["ids"][0]
            b = [r["id"] for r in store_mongo.search("", 8, where, vector=record["embedding"])]
            ok = a == b
            bad += not ok
            print(f"top-8 {'same' if ok else 'DIFF'} [{name}] like {exercise_id}")
            if not ok:
                print(f"  chroma {a}")
                print(f"  atlas  {b}")
    print("ALL MATCH" if not bad else f"{bad} differences")


if __name__ == "__main__":
    main()
