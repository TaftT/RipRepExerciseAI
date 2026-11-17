"""Filter tests against the real corpus and the local Chroma store (no network needed)."""

import pytest

from exerciseai import corpus, store
from exerciseai.filters import (
    Constraints,
    UnsupportedInjury,
    equipment_values,
    make_constraints,
    make_injury,
)


@pytest.fixture(scope="module")
def collection():
    return store.open_collection()


@pytest.fixture(scope="module")
def stored(collection):
    result = collection.get(include=["metadatas"])
    return dict(zip(result["ids"], result["metadatas"], strict=True))


def chroma_ids(collection, constraints):
    return set(collection.get(where=constraints.where(), include=[])["ids"])


def python_ids(stored, constraints):
    return {i for i, meta in stored.items() if constraints.allows(meta)}


def known_equipment():
    return {corpus.equipment(e) for e in corpus.load_exercises()}


def test_equipment_mapping():
    values, unknown = equipment_values(["Dumbbells", "resistance bands", "pull-up bar", "hoverboard"], known_equipment())
    assert values == ["bodyweight", "dumbbell", "pull_up_bar", "resistance_band"]
    assert unknown == ["hoverboard"]
    assert equipment_values(["bands"], known_equipment())[0] == ["bodyweight", "loop_band", "resistance_band"]


def test_unsupported_injury_fails_safely():
    with pytest.raises(UnsupportedInjury):
        make_injury("knee", "avoid")


def test_shoulder_counts_match_documented_numbers(stored):
    assert len(python_ids(stored, Constraints(injuries=(make_injury("shoulder", "go_easy"),)))) == 546
    assert len(python_ids(stored, Constraints(injuries=(make_injury("shoulder", "avoid"),)))) == 430


def test_chroma_matches_python_mirror(collection, stored):
    equipment, _ = equipment_values(["dumbbell"], known_equipment())
    cases = [
        Constraints(),
        Constraints(equipment=("bodyweight",)),
        Constraints(equipment=tuple(equipment)),
        Constraints(equipment=("bodyweight", "dumbbell", "flat_bench")),
        Constraints(body_parts=("chest", "back")),
        Constraints(difficulties=("beginner", "intermediate")),
        Constraints(injuries=(make_injury("shoulder", "go_easy"),)),
        Constraints(injuries=(make_injury("shoulder", "avoid"),)),
        make_constraints(
            equipment=["dumbbell"],
            body_area="upper",
            difficulties=("beginner", "intermediate"),
            injuries=[make_injury("shoulder", "avoid")],
            known_equipment=known_equipment(),
        )[0],
    ]
    for constraints in cases:
        assert chroma_ids(collection, constraints) == python_ids(stored, constraints), constraints


NOT_NEEDED = {"banded-seated-hip-abduction", "box-squat", "single-leg-box-squat",
              "floor-kettlebell-pullover", "plate-loaded-glute-drive", "smith-machine-split-squat"}


def bench_ids_from_raw_text():
    """Exercises that need a bench, worked out here from the raw tags and text (a plain substring search)."""
    found = set()
    for e in corpus.load_exercises():
        text = " ".join([e.get("name_en", ""), e.get("description_en", "")] + corpus.as_list(e.get("instructions_en"))).lower()
        if "requires_bench" in corpus.as_list(e.get("tags")) or ("bench" in text and e["id"] not in NOT_NEEDED):
            found.add(e["id"])
    return found


def raw_ids(equipment, bench_allowed):
    """Expected ids computed straight from the raw data, not from the filter code."""
    bench = bench_ids_from_raw_text()
    return {e["id"] for e in corpus.load_exercises()
            if corpus.equipment(e) in equipment and (bench_allowed or e["id"] not in bench)}


def test_bench_exercises_need_a_bench(stored):
    # 83 carry RepDB's tag; 29 more are done on a bench per their own text (35 mention one, 6 reviewed as not needing it)
    assert sum("requires_bench" in m["tags"] for m in stored.values()) == 112
    assert {i for i, m in stored.items() if "requires_bench" in m["tags"]} == bench_ids_from_raw_text()
    without = Constraints(equipment=("bodyweight", "dumbbell"))
    with_bench = Constraints(equipment=("bodyweight", "dumbbell", "flat_bench"))
    assert python_ids(stored, without) == raw_ids({"bodyweight", "dumbbell"}, bench_allowed=False)
    assert python_ids(stored, with_bench) == raw_ids({"bodyweight", "dumbbell", "flat_bench"}, bench_allowed=True)
    # a dumbbell exercise that needs a bench is blocked without one and allowed with one
    dumbbell_bench = next(i for i, m in stored.items() if m["equipment"] == "dumbbell" and "requires_bench" in m["tags"])
    assert dumbbell_bench not in python_ids(stored, without) and dumbbell_bench in python_ids(stored, with_bench)
    assert any("needs a bench" in r for r in without.explain(stored[dumbbell_bench]))
    # an exercise that only carried the bench in its text is blocked too, and a "box or bench" one is not
    assert "dumbbell-bench-pull" not in python_ids(stored, without) and "dumbbell-bench-pull" in python_ids(stored, with_bench)
    assert "box-squat" in python_ids(stored, Constraints(equipment=("bodyweight",)))
    # no equipment limit at all means no bench limit either
    assert python_ids(stored, Constraints()) == set(stored)


def test_bench_in_user_words_unlocks_bench_exercises(stored):
    constraints, _ = make_constraints(equipment=["dumbbells", "bench"], known_equipment=known_equipment())
    assert "flat_bench" in constraints.equipment
    assert any("requires_bench" in stored[i]["tags"] for i in python_ids(stored, constraints))


def test_advanced_exercises_blocked_unless_user_is_advanced(stored):
    from exerciseai.filters import clamp_difficulties

    assert clamp_difficulties(None, "beginner") == ("beginner", "intermediate")
    assert clamp_difficulties(("advanced",), "beginner") == ("beginner", "intermediate")  # falls back
    assert clamp_difficulties(("beginner", "advanced"), "intermediate") == ("beginner",)
    assert clamp_difficulties(None, "advanced") == ("beginner", "intermediate", "advanced")
    default, _ = make_constraints()
    assert len(python_ids(stored, default)) == 298 + 344  # 59 advanced exercises excluded
    advanced, _ = make_constraints(experience="advanced")
    assert len(python_ids(stored, advanced)) == 701


def test_search_respects_constraints(stored):
    constraints, _ = make_constraints(
        equipment=["dumbbell"], body_area="upper", injuries=[make_injury("shoulder", "avoid")],
        known_equipment=known_equipment(),
    )
    rows = store.search("press overhead", top_k=10, where=constraints.where())
    assert rows and all(constraints.allows(row["metadata"]) for row in rows)
