"""Tests for the workout JSON export (no network)."""

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from exerciseai import embeddings, prescription
from exerciseai.feedback import MemoryFeedbackStore
from exerciseai.agent import run_agent
from exerciseai.prescription import Item
from exerciseai.understand import Understanding
from exerciseai.workout_json import WorkoutDocument, build_document, clean_text, expand

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "docs" / "workout.schema.json"
STEPUP = "balance-dome-step-up"  # one-sided


@pytest.fixture(autouse=True)
def fake_query_embedding(monkeypatch):
    monkeypatch.setattr(embeddings, "embed_query", lambda query: [0.1] * embeddings.DIMENSIONS)


def test_one_item_per_set_with_rests_between_sets():
    plan = [Item("push-up", "default", 3, reps=10, tempo_s=4, rest_s=60)]
    items, total = expand(plan)
    assert [("rest" in i) for i in items] == [False, True, False, True, False]
    assert [i.get("rest") for i in items if "rest" in i] == [60, 60]
    assert all(i["id"] == "push-up" and i["move"] == "Push-Up" and i["type"] == "reps" and i["value"] == 10 for i in items if "move" in i)
    assert total == 240 == prescription.estimate_duration(plan)["total_s"]


def test_two_exercises_with_a_transition_and_a_hold():
    plan = [Item("push-up", "default", 2, reps=10, tempo_s=4, rest_s=45, transition_s=20),
            Item("plank", "default", 2, seconds=30, rest_s=30)]
    items, total = expand(plan, "straight")
    kinds = [(i.get("move"), i.get("type"), i.get("value"), i.get("rest")) for i in items]
    assert kinds == [("Push-Up", "reps", 10, None), (None, None, None, 45), ("Push-Up", "reps", 10, None),
                     (None, None, None, 20), ("Plank", "seconds", 30, None), (None, None, None, 30), ("Plank", "seconds", 30, None)]
    assert total == 80 + 45 + 20 + 60 + 30 == 235 == prescription.estimate_duration(plan)["total_s"]
    assert all("note" not in i for i in items)  # default tempo, no cue, no side: nothing to say
    slow, _ = expand([Item("push-up", "default", 1, reps=10, tempo_s=5)])
    assert slow[0]["note"] == "About 5 s per rep."


def test_one_sided_move_gets_a_left_and_a_right_item_per_set():
    plan = [Item(STEPUP, "default", 2, reps=10, tempo_s=3, rest_s=60)]
    items, total = expand(plan)
    assert [i.get("note") or i.get("rest") for i in items] == [
        "Left side. About 3 s per rep.", 15, "Right side. About 3 s per rep.", 60,
        "Left side. About 3 s per rep.", 15, "Right side. About 3 s per rep.",
    ]
    assert total == 210 == prescription.estimate_duration(plan)["total_s"]
    default_tempo, _ = expand([Item(STEPUP, "default", 1, reps=10, tempo_s=4)])
    assert [i.get("note") for i in default_tempo if "move" in i] == ["Left side.", "Right side."]


def test_sections_apply_to_moves_and_their_rests_and_main_omits_it():
    plan = [Item("plank", "easier", 2, seconds=20, rest_s=15, section="warmup", transition_s=15),
            Item("push-up", "default", 1, reps=10, tempo_s=4, section="main", transition_s=15),
            Item("plank", "default", 1, seconds=30, section="cooldown")]
    items, _ = expand(plan)
    assert [i.get("section") for i in items] == ["warmup", "warmup", "warmup", "warmup", None, None, "cooldown"]


def test_user_specific_cue_is_kept_and_shares_the_note_with_a_non_default_tempo():
    items, _ = expand([Item("push-up", "default", 1, reps=10, tempo_s=4, cue="Go easy on your shoulder")])
    assert items[0]["note"] == "Go easy on your shoulder."
    slow, _ = expand([Item("push-up", "default", 1, reps=10, tempo_s=5, cue="Go easy on your shoulder")])
    assert slow[0]["note"] == "Go easy on your shoulder. About 5 s per rep."
    held, _ = expand([Item("plank", "default", 1, seconds=30, cue="Stop if your lower back hurts.")])
    assert held[0]["note"] == "Stop if your lower back hurts."


def test_cue_that_repeats_the_moves_own_tips_is_dropped():
    exercise = prescription.facts()["push-up"]
    tip = exercise["tips_en"][0]
    items, _ = expand([Item("push-up", "default", 1, reps=10, tempo_s=4, cue=tip)])
    assert "note" not in items[0]
    reworded, _ = expand([Item("push-up", "default", 1, reps=10, tempo_s=4, cue=tip.upper().rstrip(".") + "!!")])
    assert "note" not in reworded[0]


def test_timed_set_of_reps_mentions_its_tempo():
    items, total = expand([Item("crunches", "default", 2, seconds=30, tempo_s=3, rest_s=60)])
    assert {k: v for k, v in items[0].items() if k != "imageUrl"} == {
        "id": "crunches", "move": "Crunches", "type": "seconds", "value": 30, "note": "About 3 s per rep."}
    assert total == 120


def test_text_is_cleaned_and_capped_and_none_fields_are_dropped():
    assert clean_text("<b>Hi</b>   there\n friend <script>x</script>", 100) == "Hi there friend x"
    assert len(clean_text("a" * 500, 60)) == 60
    document = build_document("  <h1>Leg day</h1> ", "d" * 400, ["p1", "", "p2", "p3", "p4"],
                              [Item("push-up", "default", 1, reps=10, tempo_s=4)], meta={"total_minutes": 1})
    workout = document["workouts"][0]
    assert workout["title"] == "Leg day" and len(workout["description"]) == 160 and workout["paragraphs"] == ["p1", "p2", "p3"]
    assert "section" not in workout["items"][0] and "null" not in json.dumps(document)  # no null values
    WorkoutDocument.model_validate(document)


def test_committed_json_schema_matches_the_model():
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == WorkoutDocument.model_json_schema()


def scripted(*replies):
    queue = list(replies)
    return lambda messages, tools: queue.pop(0)


GOOD = [
    {"exercise_id": "push-up", "section": "main", "level": "default", "sets": 2, "reps": 10, "tempo_s": 4,
     "rest_s": 45, "transition_s": 20, "cue": "Body in one line."},
    {"exercise_id": "bodyweight-squat", "section": "main", "level": "default", "sets": 2, "reps": 10, "tempo_s": 4,
     "rest_s": 45, "transition_s": 20},
    {"exercise_id": "plank", "section": "main", "level": "default", "sets": 2, "seconds": 30, "rest_s": 45, "transition_s": 20},
]


def test_answered_run_returns_a_valid_document_whose_ids_match_the_plan(tmp_path):
    final = AIMessage(content=json.dumps({"title": "Starter", "description": "Short.", "paragraphs": ["Why."], "items": GOOD}))
    result = run_agent("morgan", "a workout", trace_dir=tmp_path, feedback_store=MemoryFeedbackStore(),
                       understand_fn=lambda m: (Understanding(intent="workout", body_area="full"), []),
                       plan_fn=scripted(final))
    document = result.to_json()
    WorkoutDocument.model_validate(document)
    workout = document["workouts"][0]
    assert workout["title"] == "Starter" and workout["paragraphs"][0] == "Why."
    assert workout["paragraphs"][-1] == "Exercise data by RepDB (repdb.co)" and "not medical advice" in workout["paragraphs"][-2]
    assert workout["paragraphs"][1].startswith("Estimated calories: about ") and len(workout["paragraphs"]) == 6
    assert workout["paragraphs"][2].startswith("Equipment I will use:")
    assert workout["paragraphs"][3].startswith("Order: circuit of Push-Up, Bodyweight Squat, Plank")
    assert [i["id"] for i in workout["items"] if "id" in i] == ["push-up", "bodyweight-squat", "plank"] * 2
    assert document["meta"]["total_minutes"] == 6.58 and document["meta"]["estimated_kcal"] > 0
    assert document["meta"]["attribution"] == "Exercise data by RepDB (repdb.co)"
    assert json.loads(result.trace_path.read_text(encoding="utf-8"))["document"] == document


def test_refusal_returns_an_empty_list_and_the_reason(tmp_path):
    result = run_agent("morgan", "start a timer", trace_dir=tmp_path, feedback_store=MemoryFeedbackStore(),
                       understand_fn=lambda m: (Understanding(intent="timer"), []))
    assert result.to_json() == {"workouts": [], "meta": {"outcome": "refused:timer", "message": result.answer}}


def test_info_paragraphs_come_from_meta_in_a_fixed_order_and_are_not_capped():
    meta = {"total_minutes": 11.1, "estimated_kcal": 46, "requested_minutes": 12,
            "notes": ["Treating your shoulder as: go easy.", "Using equipment: dumbbell."],
            "attribution": "Exercise data by RepDB (repdb.co)", "disclaimer": "Not medical advice."}
    document = build_document("t", "d", ["m1", "m2", "m3", "m4"], [Item("push-up", "default", 1, reps=10, tempo_s=4)], meta)
    assert document["workouts"][0]["paragraphs"] == [
        "m1", "m2", "m3",  # the model gets three; code adds the rest
        "Estimated calories: about 46 kcal (an estimate from MET values and active time only).",
        "Requested time: 12 minutes. This plan takes about 11.1 minutes including rests.",
        "Treating your shoulder as: go easy. Using equipment: dumbbell.",
        "Not medical advice.",
        "Exercise data by RepDB (repdb.co)",
    ]
    bare = build_document("t", "d", [], [Item("push-up", "default", 1, reps=10, tempo_s=4)], {"estimated_kcal": 9})
    assert bare["workouts"][0]["paragraphs"] == ["Estimated calories: about 9 kcal (an estimate from MET values and active time only)."]


def _moves(items):
    return [i["id"] for i in items if "id" in i]


def _trio(sets=3):
    return [Item("push-up", "default", sets, reps=10, tempo_s=4, rest_s=45, transition_s=20),
            Item("bodyweight-squat", "default", sets, reps=10, tempo_s=4, rest_s=40, transition_s=25),
            Item("plank", "default", sets, seconds=30, rest_s=35, transition_s=30)]


def test_three_equal_set_moves_become_a_circuit_by_default():
    items, _ = expand(_trio())
    assert _moves(items) == ["push-up", "bodyweight-squat", "plank"] * 3


def test_straight_keeps_all_sets_of_a_move_together():
    items, _ = expand(_trio(), "straight")
    assert _moves(items) == ["push-up"] * 3 + ["bodyweight-squat"] * 3 + ["plank"] * 3


def test_superset_alternates_pairs_and_leaves_the_odd_move_straight():
    items, _ = expand(_trio(2), "superset")
    assert _moves(items) == ["push-up", "bodyweight-squat"] * 2 + ["plank"] * 2


def test_two_equal_set_moves_default_to_a_superset():
    items, _ = expand(_trio()[:2])
    assert _moves(items) == ["push-up", "bodyweight-squat"] * 3


@pytest.mark.parametrize("arrangement", [None, "straight", "superset", "circuit"])
def test_every_arrangement_takes_exactly_the_same_time(arrangement):
    plan = _trio() + [Item("db-squat", "default", 2, reps=12, tempo_s=4, rest_s=30, transition_s=20)]
    assert expand(plan, arrangement)[1] == prescription.estimate_duration(plan)["total_s"]


def test_unequal_set_counts_are_not_mixed():
    plan = [_trio()[0], Item("bodyweight-squat", "default", 2, reps=10, tempo_s=4)]
    assert _moves(expand(plan)[0]) == ["push-up"] * 3 + ["bodyweight-squat"] * 2


def test_warmup_and_single_set_moves_stay_in_place():
    plan = [Item("bodyweight-squat", "default", 3, reps=10, tempo_s=4, section="warmup"), *_trio(),
            Item("plank", "default", 1, seconds=30, section="cooldown")]
    ids = _moves(expand(plan)[0])
    assert ids[:3] == ["bodyweight-squat"] * 3 and ids[-1] == "plank"
    assert ids[3:12] == ["push-up", "bodyweight-squat", "plank"] * 3


def test_pause_after_a_set_is_the_moves_rest_and_after_its_last_set_its_transition():
    items, _ = expand(_trio(2))
    assert [i["rest"] for i in items if "rest" in i] == [45, 40, 35, 20, 25]


def test_a_long_run_is_split_into_balanced_circuits():
    from exerciseai.workout_json import arrange
    assert [len(g) for g in arrange([Item("push-up", "default", 2, reps=10)] * 6)] == [3, 3]
    assert [len(g) for g in arrange([Item("push-up", "default", 2, reps=10)] * 7)] == [4, 3]


def test_a_one_sided_move_keeps_both_sides_together_inside_a_circuit():
    plan = [Item(STEPUP, "default", 2, reps=10, tempo_s=4, rest_s=30), *_trio(2)[:2]]
    items, _ = expand(plan, "circuit")
    assert _moves(items)[:3] == [STEPUP, STEPUP, "push-up"]


def test_the_document_states_the_order_and_has_the_same_total():
    plan = _trio()
    plain = build_document("t", "d", [], plan, meta={"total_minutes": 1}, arrangement="straight")
    circuit = build_document("t", "d", [], plan, meta={"total_minutes": 1})
    assert any("circuit of Push-Up" in p for p in circuit["workouts"][0]["paragraphs"])
    assert not any(p.startswith("Order:") for p in plain["workouts"][0]["paragraphs"])
    assert circuit["meta"]["order"].startswith("Order: circuit of")


def test_the_users_arrangement_reaches_the_exported_order(tmp_path):
    final = AIMessage(content=json.dumps({"title": "Starter", "description": "Short.", "paragraphs": ["Why."], "items": GOOD}))
    result = run_agent("morgan", "a workout, all sets in a row", trace_dir=tmp_path, feedback_store=MemoryFeedbackStore(),
                       understand_fn=lambda m: (Understanding(intent="workout", body_area="full", arrangement="straight"), []),
                       plan_fn=scripted(final))
    workout = result.to_json()["workouts"][0]
    assert [i["id"] for i in workout["items"] if "id" in i] == ["push-up"] * 2 + ["bodyweight-squat"] * 2 + ["plank"] * 2
    assert not any(p.startswith("Order:") for p in workout["paragraphs"])


def prescription_facts():
    from exerciseai import prescription

    return prescription.facts()


def test_each_move_step_carries_repdbs_picture_and_rests_do_not():
    from exerciseai import moves

    document = build_document("t", "d", ["p"], [Item("push-up", "default", 1, reps=10, tempo_s=4, rest_s=30)], meta={})
    moves_only = [i for i in document["workouts"][0]["items"] if "move" in i]
    expected = moves.image_url(prescription_facts()["push-up"])
    assert expected.startswith("https://raw.githubusercontent.com/RepDB/exercise-dataset/") and "push-up" in expected
    assert all(i["imageUrl"] == expected for i in moves_only)
    assert all("imageUrl" not in i for i in document["workouts"][0]["items"] if "rest" in i)
