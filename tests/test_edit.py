"""Edit operations on a draft: untouched steps stay exact, every new move is checked. No corpus or network needed."""

import copy
import json

from exerciseai.edit import Draft, apply_operations, blocked_steps, is_locked, parse_operations

EXERCISES = {
    "squat": {"id": "squat", "name_en": "Squat", "force_type": "dynamic"},
    "lunge": {"id": "lunge", "name_en": "Lunge", "force_type": "dynamic"},
    "push-up": {"id": "push-up", "name_en": "Push-up", "force_type": "dynamic"},
    "plank": {"id": "plank", "name_en": "Plank", "force_type": "static", "images": {"flat": {"start": "p/start.png"}}},
}


def check(exercise_id):
    return "loads the knee (injury level: avoid)" if exercise_id == "lunge" else None


def draft():
    return Draft(
        title="Legs",
        description="d",
        paragraphs=["p"],
        items=[
            {"id": "a", "move": "Squat", "type": "reps", "value": 10, "note": "slow"},
            {"id": "r1", "rest": 20},
            {"id": "b", "move": "Lunge", "type": "reps", "value": 8},
            {"id": "r2", "rest": 20},
            {"id": "c", "move": "My own move", "type": "reps", "value": 5, "note": "mine"},
            {"id": "d", "move": "Squat", "type": "stopwatch", "value": 0},
        ],
    )


def run(*raw_ops, start=None):
    ops, problems = parse_operations(json.dumps({"operations": list(raw_ops)}))
    assert problems == []
    return apply_operations(start or draft(), ops, EXERCISES, check)


def ids(result):
    return [item["id"] for item in result.draft.items]


def test_no_operations_changes_nothing():
    result = run()
    assert result.draft == draft() and not result.changed


def test_the_input_draft_is_never_modified():
    original = draft()
    before = copy.deepcopy(original)
    run({"op": "remove", "step": "a"}, start=original)
    assert original == before


def test_untouched_steps_come_back_exactly():
    result = run({"op": "set_amount", "step": "a", "type": "reps", "value": 12})
    assert result.draft.items[2:] == draft().items[2:]
    assert result.draft.items[0] == {"id": "a", "move": "Squat", "type": "reps", "value": 12, "note": "slow"}


def test_remove_takes_the_rest_after_it():
    assert ids(run({"op": "remove", "step": "a"})) == ["b", "r2", "c", "d"]


def test_removing_the_last_move_takes_the_rest_before_it():
    assert ids(run({"op": "remove", "step": "d"})) == ["a", "r1", "b", "r2", "c"]


def test_cannot_remove_the_only_move():
    start = Draft("t", "", [], [{"id": "a", "move": "Squat", "type": "reps", "value": 10}])
    result = run({"op": "remove", "step": "a"}, start=start)
    assert result.draft.items == start.items and "at least one move" in result.problems[0]


def test_cannot_remove_a_rest_or_a_missing_step():
    result = run({"op": "remove", "step": "r1"}, {"op": "remove", "step": "zzz"})
    assert not result.changed and len(result.problems) == 2


def test_replace_swaps_the_move_in_place_with_a_new_id_and_drops_the_old_note():
    result = run({"op": "replace", "step": "a", "exercise_id": "push-up", "type": "reps", "value": 9})
    assert result.draft.items[0] == {"id": "new-1", "move": "Push-up", "type": "reps", "value": 9}
    assert result.changes == ["Replaced Squat with Push-up."]


def test_replace_keeps_the_section_of_the_step():
    start = draft()
    start.items[0]["section"] = "warmup"
    result = run({"op": "replace", "step": "a", "exercise_id": "push-up", "type": "reps", "value": 9}, start=start)
    assert result.draft.items[0]["section"] == "warmup"


def test_a_move_the_user_cannot_do_is_refused_with_the_reason():
    result = run({"op": "replace", "step": "a", "exercise_id": "lunge", "type": "reps", "value": 8})
    assert result.draft.items == draft().items
    assert "loads the knee" in result.problems[0]


def test_a_move_outside_the_corpus_is_refused():
    result = run({"op": "add", "after": "a", "exercise_id": "made-up", "type": "reps", "value": 8})
    assert not result.changed and "not an exercise I can use" in result.problems[0]


def test_the_persons_own_and_other_amount_type_moves_are_locked():
    assert is_locked(draft().items[4], EXERCISES) and is_locked(draft().items[5], EXERCISES)
    assert not is_locked(draft().items[0], EXERCISES)
    result = run(
        {"op": "set_amount", "step": "c", "type": "reps", "value": 8},
        {"op": "replace", "step": "d", "exercise_id": "squat", "type": "reps", "value": 8},
        {"op": "set_section", "step": "c", "section": "cooldown"},
    )
    assert result.draft.items == draft().items and len(result.problems) == 3


def test_a_locked_move_can_still_be_removed():
    assert "c" not in ids(run({"op": "remove", "step": "c"}))


def test_add_after_a_move_with_a_rest_puts_it_after_that_rest_with_a_matching_rest():
    result = run({"op": "add", "after": "a", "exercise_id": "push-up", "type": "reps", "value": 10})
    assert ids(result)[:5] == ["a", "r1", "new-1", "new-2", "b"]
    assert result.draft.items[3] == {"id": "new-2", "rest": 20}


def test_add_after_the_last_move_puts_a_rest_before_it():
    result = run({"op": "add", "after": "d", "exercise_id": "push-up", "type": "reps", "value": 10})
    assert ids(result)[-2:] == ["new-2", "new-1"] and result.draft.items[-2] == {"id": "new-2", "rest": 20}


def test_add_first_and_a_hold_with_its_picture_and_section():
    result = run({"op": "add", "after": None, "exercise_id": "plank", "type": "seconds", "value": 30, "section": "cooldown"})
    first = result.draft.items[0]
    assert (first["id"], first["move"], first["type"], first["value"], first["section"]) == ("new-1", "Plank", "seconds", 30, "cooldown")
    assert first["imageUrl"].endswith("p/start.png")
    assert result.draft.items[1] == {"id": "new-2", "rest": 20, "section": "cooldown"}


def test_a_hold_cannot_be_given_reps():
    result = run({"op": "add", "after": "a", "exercise_id": "plank", "type": "reps", "value": 10})
    assert not result.changed and "needs seconds" in result.problems[0]


def test_amounts_outside_the_range_are_refused():
    result = run({"op": "set_amount", "step": "a", "type": "reps", "value": 500}, {"op": "set_amount", "step": "a", "type": "seconds", "value": 5})
    assert not result.changed and len(result.problems) == 2


def test_new_ids_never_collide_with_existing_ones():
    start = draft()
    start.items[0]["id"] = "new-1"
    result = run({"op": "add", "after": "b", "exercise_id": "push-up", "type": "reps", "value": 10}, start=start)
    assert len(set(ids(result))) == len(ids(result))


def test_set_section_and_text():
    result = run(
        {"op": "set_section", "step": "a", "section": "warmup"},
        {"op": "set_text", "title": "  <b>Knee-friendly legs</b> ", "description": "Easy on the knees"},
    )
    assert result.draft.items[0]["section"] == "warmup"
    assert result.draft.title == "Knee-friendly legs" and result.draft.description == "Easy on the knees"
    assert run({"op": "set_section", "step": "a", "section": "main"}, start=result.draft).draft.items[0].get("section") is None


def test_a_bad_operation_is_skipped_and_reported_not_fatal():
    ops, problems = parse_operations('{"operations": [{"op": "explode"}, {"op": "remove", "step": "a"}, {"op": "remove"}]}')
    assert len(ops) == 1 and len(problems) == 2


def test_replies_that_are_not_operations_are_reported():
    assert parse_operations("sorry")[1] and parse_operations('{"nope": 1}')[1] and parse_operations("{bad json}")[1]
    assert parse_operations('```json\n{"operations": []}\n```') == ([], [])


def test_blocked_steps_names_moves_the_current_limits_forbid():
    assert blocked_steps(draft(), EXERCISES, check) == [("b", "loads the knee (injury level: avoid)")]


def test_a_workout_from_the_editor_is_checked():
    from exerciseai.edit import draft_from_json

    good = {"title": "t", "description": "", "paragraphs": [], "items": [{"id": "a", "move": "Squat", "type": "reps", "value": 5}]}
    assert draft_from_json(good).items == good["items"]
    for bad in (None, {**good, "title": 5}, {**good, "items": []}, {**good, "items": [{"id": "r", "rest": 5}]},
                {**good, "items": [{"id": "a", "move": "Squat", "type": "reps", "value": True}]},
                {**good, "items": [{"move": "Squat", "type": "reps", "value": 5}]},
                {**good, "items": [{"id": "r", "rest": -5}, good["items"][0]]}):
        try:
            draft_from_json(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_length_estimate_counts_reps_at_four_seconds_and_skips_other_amounts():
    from exerciseai.edit import estimate_minutes

    assert estimate_minutes([
        {"id": "a", "move": "Squat", "type": "reps", "value": 15},
        {"id": "r", "rest": 30},
        {"id": "b", "move": "Plank", "type": "seconds", "value": 30},
        {"id": "c", "move": "Run", "type": "distance", "value": 2},
    ]) == 2.0
