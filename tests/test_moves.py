"""Tests for the moves export (uses the local RepDB data)."""

import json

from exerciseai import corpus, moves


def exercises():
    return corpus.load_exercises()


def by_id(document):
    return {m["id"]: m for m in document["moves"]}


def test_every_exercise_is_exported_once_in_the_app_format():
    document = moves.build_moves(exercises())
    items = document["moves"]
    assert len(items) == 701 and len({m["id"] for m in items}) == 701
    assert document["attribution"] == "Exercise data by RepDB (repdb.co)"
    for move in items:
        assert move["activity"] == "Workout"
        assert move["name"] and move["howTo"] and move["tags"]
        assert move["suggested"]["type"] in ("reps", "seconds") and move["suggested"]["value"] > 0
        assert move["imageUrl"].startswith("https://") and move["imageUrl"].endswith(".webp")
    assert json.loads(json.dumps(document)) == document


def test_push_up_and_plank_shapes():
    moves_by_id = by_id(moves.build_moves(exercises()))
    push_up, plank = moves_by_id["push-up"], moves_by_id["plank"]
    assert push_up["suggested"] == {"type": "reps", "value": 10} and push_up["repSeconds"] == 4
    assert push_up["equipment"] == [] and push_up["tags"][0] == "chest"
    assert plank["suggested"] == {"type": "seconds", "value": 30} and "repSeconds" not in plank


def test_cardio_is_timed_and_has_no_rep_seconds():
    document = moves.build_moves(exercises())
    cardio = [m for m in document["moves"] if "cardio" in m["tags"]]
    assert len(cardio) == 19
    assert all(m["suggested"]["type"] == "seconds" and "repSeconds" not in m for m in cardio)


def test_equipment_names_are_standardized():
    names = {name for m in moves.build_moves(exercises())["moves"] for name in m["equipment"]}
    assert not any("_" in name for name in names)
    assert {"bench", "pull-up bar", "EZ bar", "resistance band", "dumbbell"} <= names
    assert moves.equipment_name("some_new_machine") == "some new machine"


def test_bench_is_added_when_an_exercise_requires_one():
    moves_by_id = by_id(moves.build_moves(exercises()))
    assert moves_by_id["db-bench-press"]["equipment"] == ["dumbbell", "bench"]
    required = [e for e in exercises() if "requires_bench" in e.get("tags", [])]
    assert len(required) == 83
    assert all("bench" in moves_by_id[e["id"]]["equipment"] for e in required)


def test_image_choice_and_base_url():
    one = {"id": "x", "images": {"flat": {"start": "a-start.webp", "peak": "a-peak.webp"}}}
    assert moves.image_url(one, "https://cdn.example/img/", "start") == "https://cdn.example/img/a-start.webp"
    assert moves.image_url(one, "https://cdn.example", "peak") == "https://cdn.example/a-peak.webp"
    main_only = {"id": "y", "images": {"flat": {"main": "b-main.webp"}}}
    assert moves.image_url(main_only, "https://h", "peak") == "https://h/b-main.webp"


def test_how_to_includes_instructions_and_tips():
    text = moves.how_to({"instructions_en": ["Do this.", "Then that."], "tips_en": ["Stay low."]})
    assert text == "Do this. Then that. Tip: Stay low."
    assert moves.how_to({"instructions_en": ["Only steps."], "tips_en": []}) == "Only steps."
