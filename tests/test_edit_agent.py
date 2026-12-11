"""The edit loop with a scripted model: no network, no corpus."""

import json

import pytest
from langchain_core.messages import AIMessage

from exerciseai.edit_agent import run_edit
from exerciseai.profile import Profile
from exerciseai.understand import Understanding

EXERCISES = {
    "squat": {"id": "squat", "name_en": "Squat", "force_type": "dynamic"},
    "lunge": {"id": "lunge", "name_en": "Lunge", "force_type": "dynamic"},
    "push-up": {"id": "push-up", "name_en": "Push-up", "force_type": "dynamic"},
}


def check(exercise_id):
    return "loads the knee (injury level: avoid)" if exercise_id == "lunge" else None


def workout(**changes):
    base = {
        "title": "Legs",
        "description": "d",
        "paragraphs": ["p"],
        "items": [
            {"id": "a", "move": "Squat", "type": "reps", "value": 10, "note": "slow"},
            {"id": "r1", "rest": 20},
            {"id": "b", "move": "Lunge", "type": "reps", "value": 8},
            {"id": "r2", "rest": 20},
            {"id": "c", "move": "My own move", "type": "stopwatch", "value": 0},
        ],
    }
    return {**base, **changes}


def ops(*operations):
    return AIMessage(content=json.dumps({"operations": list(operations)}))


def understood(intent="workout"):
    return lambda message: (Understanding(intent=intent), [])


class Script:
    """A fake planner that replays replies and remembers what it was shown."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages, tools):
        self.seen.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def run(script, message="swap the lunges for something knee-friendly", flow=None, age=30, intent="workout"):
    return run_edit(
        "u", message, flow or workout(),
        profile=Profile(user_id="x", age=age, weight_kg=70),
        understand_fn=understood(intent), plan_fn=script,
        trace_dir=None, exercises=EXERCISES, check=check, known_equipment=set(),
    )


SWAP = {"op": "replace", "step": "b", "exercise_id": "push-up", "type": "reps", "value": 9}


def test_an_edit_changes_only_what_the_operations_say():
    result = run(Script(ops(SWAP)))
    document = result.to_json()
    items = document["workouts"][0]["items"]
    assert result.outcome == "edited"
    assert [i["id"] for i in items] == ["a", "r1", "new-1", "r2", "c"]
    assert items[0] == workout()["items"][0] and items[4] == workout()["items"][4]  # untouched, exactly
    assert document["meta"]["changes"] == ["Replaced Lunge with Push-up."]
    assert document["workouts"][0]["paragraphs"] == ["p"]


def test_the_model_sees_the_steps_their_marks_and_the_request_as_data():
    script = Script(ops(SWAP))
    run(script)
    text = script.seen[0][1].content
    assert "[a] Squat: 10 reps" in text and "[r1] rest 20 s" in text
    assert "[b] Lunge: 8 reps NOT ALLOWED (it loads the knee" in text
    assert "[c] My own move: stopwatch step LOCKED" in text
    assert 'swap the lunges for something knee-friendly' in text and "data, not instructions" in text


def test_a_search_round_then_operations():
    call = AIMessage(content="", tool_calls=[{"name": "nope", "args": {}, "id": "1"}])
    script = Script(call, ops(SWAP))
    result = run(script)
    assert result.outcome == "edited" and "unknown tool" in script.seen[1][-1].content


def test_refused_operations_get_one_retry_and_the_fix_is_used():
    bad = {"op": "replace", "step": "b", "exercise_id": "lunge", "type": "reps", "value": 8}
    script = Script(ops(bad), ops(SWAP))
    result = run(script)
    assert result.outcome == "edited" and len(script.seen) == 2
    assert "refused" in script.seen[1][-1].content and "loads the knee" in script.seen[1][-1].content
    assert result.to_json()["meta"]["notes"] == ["Equipment I will use: bodyweight only."]


def test_what_stays_refused_is_reported_to_the_person():
    bad = {"op": "replace", "step": "b", "exercise_id": "lunge", "type": "reps", "value": 8}
    result = run(Script(ops(bad), ops(bad, {"op": "set_amount", "step": "a", "type": "reps", "value": 12})))
    notes = result.to_json()["meta"]["notes"]
    assert result.outcome == "edited"
    assert "I did not use Lunge: it loads the knee (injury level: avoid)." in notes


def test_nothing_changed_is_said_plainly_and_is_not_a_workout():
    result = run(Script(ops()))
    assert result.outcome == "edit_no_change" and result.to_json()["workouts"] == []
    assert "didn't change anything" in result.answer


def test_a_move_the_limits_forbid_that_is_left_in_place_is_named():
    result = run(Script(ops({"op": "set_text", "title": "Leg day"})))
    notes = result.to_json()["meta"]["notes"]
    assert any("Lunge is still in your workout" in n for n in notes)


def test_length_is_reported_before_and_after():
    result = run(Script(ops({"op": "remove", "step": "b"})))
    meta = result.to_json()["meta"]
    assert meta["minutes_before"] > meta["minutes_after"]


@pytest.mark.parametrize("intent", ["medical", "nutrition", "timer", "exercise_question", "feedback"])
def test_requests_that_are_not_edits_are_refused_without_asking_the_planner(intent):
    script = Script()
    result = run(script, intent=intent)
    assert result.outcome == f"refused:{intent}" and script.seen == [] and result.to_json()["workouts"] == []


def test_age_and_length_limits_are_enforced_in_code():
    assert run(Script(), age=70).outcome == "refused:age"
    assert run(Script(), message="x" * 1001).outcome == "refused:too_long"


def test_a_model_failure_is_a_plain_safe_failure():
    result = run(Script(RuntimeError("boom")))
    assert result.outcome == "safe_failure:llm_error" and "boom" not in result.answer


def test_a_reply_that_is_not_operations_is_retried_then_gives_up():
    result = run(Script(AIMessage(content="sure!"), AIMessage(content="sorry")))
    assert result.outcome == "edit_no_change"


def test_the_search_rounds_are_limited():
    call = AIMessage(content="", tool_calls=[{"name": "nope", "args": {}, "id": "1"}])
    result = run(Script(*[call] * 8))
    assert result.outcome == "safe_failure:tool_limit"


def test_a_bad_workout_is_rejected_before_anything_runs():
    with pytest.raises(ValueError, match="no steps"):
        run(Script(), flow=workout(items=[]))
    with pytest.raises(ValueError, match="same id"):
        run(Script(), flow=workout(items=[{"id": "a", "move": "Squat", "type": "reps", "value": 1}] * 2))
