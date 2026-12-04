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


@pytest.mark.parametrize("area", ["wrist", "elbow", "ankle", "neck", "feet", "hoverboard"])
def test_unsupported_injury_fails_safely(area):
    with pytest.raises(UnsupportedInjury):
        make_injury(area, "avoid")


@pytest.mark.parametrize("words, area", [
    ("lower back", "lower_back"), ("Lower Back", "lower_back"), ("lower-back", "lower_back"), ("lower_back", "lower_back"),
    ("low back", "lower_back"), ("lumbar", "lower_back"), ("knees", "knee"), ("Shoulder", "shoulder"),
    ("arm", "arms"), ("Arms", "arms"), ("forearm", "arms"), ("hip", "hips"), ("hips", "hips"), ("groin", "groin"),
    ("upper back", "upper_back"), ("upper-back", "upper_back"), ("back", "back"), ("whole back", "back")])
def test_area_words_map_to_supported_areas(words, area):
    assert make_injury(words, "avoid").area == area


def muscles_of(e):
    return set(corpus.as_list(e.get("primary_muscles"))) | set(corpus.as_list(e.get("secondary_muscles")))


def raw_allowed(muscles, tag, level, avoid_needs_tag=False):
    """Allowed ids worked out from the raw data with the rule written out in the test."""
    allowed = set()
    for e in corpus.load_exercises():
        free, tagged = not (muscles_of(e) & muscles), tag in corpus.as_list(e.get("tags"))
        ok = (free or tagged) if level == "go_easy" else (free and (tagged or not avoid_needs_tag))
        if ok:
            allowed.add(e["id"])
    return allowed


def raw_allowed_untagged(muscles, level, tag=None, avoid_needs_tag=False):
    """Allowed ids for an area without a safe tag, worked out from the raw data: go easy drops exercises where the
    muscles are primary movers; avoid drops any exercise that lists them (and, for the whole back, needs the tag)."""
    allowed = set()
    for e in corpus.load_exercises():
        primary = set(corpus.as_list(e.get("primary_muscles")))
        if level == "go_easy":
            ok = not (primary & muscles)
        else:
            ok = not (muscles_of(e) & muscles) and (not avoid_needs_tag or tag in corpus.as_list(e.get("tags")))
        if ok:
            allowed.add(e["id"])
    return allowed


UNTAGGED_AREAS = {
    "arms": ({"biceps_brachii", "triceps_brachii", "brachialis", "brachioradialis", "forearm_flexors", "forearm_extensors", "forearms"}, None, False),
    "groin": ({"adductors"}, None, False),
    "upper_back": ({"rhomboids", "trapezius", "latissimus_dorsi"}, None, False),
    "hips": ({"hip_flexors", "gluteus_medius", "gluteus_maximus", "adductors", "abductors"}, None, False),
    "back": ({"rhomboids", "trapezius", "latissimus_dorsi", "erector_spinae", "quadratus_lumborum"}, "lower_back_safe", True),
}


@pytest.mark.parametrize("area", list(UNTAGGED_AREAS))
def test_new_areas_match_the_raw_data_and_go_easy_is_looser_than_avoid(stored, area):
    muscles, tag, needs_tag = UNTAGGED_AREAS[area]
    easy = python_ids(stored, Constraints(injuries=(make_injury(area, "go_easy"),)))
    avoid = python_ids(stored, Constraints(injuries=(make_injury(area, "avoid"),)))
    assert easy == raw_allowed_untagged(muscles, "go_easy")
    assert avoid == raw_allowed_untagged(muscles, "avoid", tag, needs_tag)
    assert avoid < easy and 0 < len(avoid)  # strictly fewer exercises when avoiding, and some remain


def test_new_area_reasons_say_why(stored):
    curl = next(i for i, m in stored.items() if "biceps_brachii" in m["primary_muscles"])
    row = next(i for i, m in stored.items() if "biceps_brachii" in m["secondary_muscles"] and "biceps_brachii" not in m["primary_muscles"])
    easy, avoid = (Constraints(injuries=(make_injury("arm", level),)) for level in ("go_easy", "avoid"))
    assert any("mainly works the arms" in r for r in easy.explain(stored[curl]))
    assert easy.allows(stored[row]) and not avoid.allows(stored[row])  # secondary use: fine when going easy, not when avoiding
    assert any("loads the arms" in r for r in avoid.explain(stored[row]))


def test_knee_and_lower_back_counts_match_the_raw_data(stored):
    for area, muscles, tag, needs_tag, counts in [
        ("knee", {"quadriceps"}, "knee_safe", False, (599, 524)),
        ("lower_back", {"erector_spinae", "quadratus_lumborum"}, "lower_back_safe", True, (561, 300)),
    ]:
        for level, expected in zip(("go_easy", "avoid"), counts):
            allowed = python_ids(stored, Constraints(injuries=(make_injury(area, level),)))
            assert allowed == raw_allowed(muscles, tag, level, needs_tag) and len(allowed) == expected, (area, level)


def test_lower_back_avoid_needs_the_tag_but_shoulder_avoid_does_not(stored):
    row = next(i for i, m in stored.items() if m["name"] == "Bent-Over Barbell Row")
    assert "erector_spinae" not in stored[row]["muscles"] and "lower_back_safe" not in stored[row]["tags"]
    avoid = Constraints(injuries=(make_injury("lower back", "avoid"),))
    assert row not in python_ids(stored, avoid)
    assert any("not marked safe for the lower back" in r for r in avoid.explain(stored[row]))
    assert len(python_ids(stored, Constraints(injuries=(make_injury("shoulder", "avoid"),)))) == 430  # unchanged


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
        Constraints(injuries=(make_injury("knee", "go_easy"),)),
        Constraints(injuries=(make_injury("knee", "avoid"),)),
        Constraints(injuries=(make_injury("lower back", "go_easy"),)),
        Constraints(injuries=(make_injury("lower back", "avoid"),)),
        Constraints(injuries=(make_injury("knee", "avoid"), make_injury("lower back", "avoid"), make_injury("shoulder", "go_easy"))),
        *(Constraints(injuries=(make_injury(area, level),)) for area in UNTAGGED_AREAS for level in ("go_easy", "avoid")),
        Constraints(injuries=(make_injury("hips", "avoid"), make_injury("arms", "go_easy"), make_injury("knee", "go_easy"))),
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
