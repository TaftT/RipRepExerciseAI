"""Graph tests with scripted models (no network): routes, limits, retries, and safe failures."""

import json

import pytest
from langchain_core.messages import AIMessage

from exerciseai import embeddings
from exerciseai.agent import MAX_MESSAGE_CHARS, run_agent
from exerciseai.understand import Understanding


@pytest.fixture(autouse=True)
def fake_query_embedding(monkeypatch):
    monkeypatch.setattr(embeddings, "embed_query", lambda query: [0.1] * embeddings.DIMENSIONS)


def understood(**kw):
    return lambda message: (Understanding(**{"intent": "workout", **kw}), [])


def never(*args, **kwargs):
    raise AssertionError("this model call should not happen")


def reply(content="", calls=(), tokens=100):
    tool_calls = [{"name": n, "args": a, "id": f"call-{i}"} for i, (n, a) in enumerate(calls)]
    return AIMessage(content=content, tool_calls=tool_calls,
                     usage_metadata={"input_tokens": tokens, "output_tokens": 10, "total_tokens": tokens + 10})


def item(exercise_id, **kw):
    base = {"exercise_id": exercise_id, "section": "main", "level": "default", "sets": 2, "reps": 10,
            "seconds": None, "tempo_s": 4, "rest_s": 45, "transition_s": 20, "reason": "x"}
    return {**base, **kw}


GOOD = [item("push-up"), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
UPPER_ONLY = [item("push-up")]


def final(items, intro="A balanced workout."):
    return reply(json.dumps({"intro": intro, "items": items}))


def scripted(*replies):
    queue = list(replies)
    return lambda messages, tools: queue.pop(0)


def trace_of(result):
    return json.loads(result.trace_path.read_text(encoding="utf-8"))


def run(tmp_path, message="a workout", user="alex", **kw):
    return run_agent(user, message, trace_dir=tmp_path, **kw)


def test_timer_is_refused_without_calling_the_planner(tmp_path):
    result = run(tmp_path, understand_fn=understood(intent="timer"), plan_fn=never)
    assert result.outcome == "refused:timer" and "timer capabilities" in result.answer
    assert trace_of(result)["outcome"] == "refused:timer"


@pytest.mark.parametrize("intent, expected", [("medical", "medical advice"), ("nutrition", "nutrition"), ("other", "plan workouts")])
def test_other_out_of_scope_intents(tmp_path, intent, expected):
    result = run(tmp_path, understand_fn=understood(intent=intent), plan_fn=never)
    assert result.outcome == f"refused:{intent}" and expected in result.answer


def test_age_outside_range_is_refused_before_any_model_call(tmp_path):
    result = run(tmp_path, user="kai", understand_fn=never, plan_fn=never)
    assert result.outcome == "refused:age" and "18 to 64" in result.answer


def test_exercise_question_has_its_own_route(tmp_path):
    result = run(tmp_path, understand_fn=understood(intent="exercise_question"), plan_fn=never)
    assert result.outcome == "refused:exercise_question"


def test_message_too_long_is_rejected(tmp_path):
    result = run(tmp_path, "x" * (MAX_MESSAGE_CHARS + 1), understand_fn=never, plan_fn=never)
    assert result.outcome == "refused:too_long"
    assert len(trace_of(result)["message"]) < 300


def test_unsupported_injury_fails_safely_and_names_the_area(tmp_path):
    result = run(tmp_path, understand_fn=understood(injuries=[{"area": "wrist", "level": "avoid"}]), plan_fn=never)
    assert result.outcome == "safe_failure:unsupported_injury" and "wrist" in result.answer
    assert "shoulder, knee, or lower back" in result.answer


def test_happy_path_uses_tools_and_code_renders_the_numbers(tmp_path):
    plan_fn = scripted(
        reply(calls=[("search_exercises", {"query": "core", "top_k": 3}), ("check_plan", {"items": GOOD})]),
        final(GOOD),
    )
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    assert result.outcome == "answered"
    assert "Push-Up" in result.answer and "Total time: about 6.6 min" in result.answer  # 125 + 125 + 105 s plus 40 s of transitions = 395 s
    assert "Exercise data by RepDB" in result.answer and "not medical advice" in result.answer
    trace = trace_of(result)
    assert trace["counters"]["tool_rounds"] == 1 and trace["counters"]["tool_calls"] == 2
    assert [e["name"] for e in trace["events"] if e["node"] == "tool"] == ["search_exercises", "check_plan"]
    assert trace["total_tokens"] == sum(u["prompt_tokens"] + u["completion_tokens"] for u in trace["usage"]) == 220


def test_invalid_plan_gets_feedback_then_succeeds(tmp_path):
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(UPPER_ONLY), final(GOOD)))
    assert result.outcome == "answered"
    trace = trace_of(result)
    assert trace["counters"]["retries"] == 1
    assert any("lower" in err for e in trace["events"] if e["node"] == "validate" for err in e["errors"])


def test_plan_that_never_passes_ends_in_safe_failure(tmp_path):
    result = run(tmp_path, understand_fn=understood(body_area="full"),
                 plan_fn=scripted(final(UPPER_ONLY), final(UPPER_ONLY), final(UPPER_ONLY)))
    assert result.outcome == "safe_failure:validation_failed" and "not giving you an unchecked plan" in result.answer
    assert trace_of(result)["counters"]["retries"] == 3


def test_invalid_json_from_the_planner_counts_as_a_failed_check(tmp_path):
    result = run(tmp_path, understand_fn=understood(), plan_fn=scripted(reply("here is a plan!"), final(GOOD)))
    assert result.outcome == "answered" and trace_of(result)["counters"]["retries"] == 1


def test_empty_replies_are_re_asked_without_using_a_validation_retry(tmp_path):
    result = run(tmp_path, understand_fn=understood(), plan_fn=scripted(reply(""), reply("  "), final(GOOD)))
    counters = trace_of(result)["counters"]
    assert result.outcome == "answered" and counters["empty_replies"] == 2 and counters["retries"] == 0


def test_empty_replies_beyond_their_budget_count_as_failed_checks(tmp_path):
    result = run(tmp_path, understand_fn=understood(), plan_fn=scripted(reply(""), reply(""), reply(""), final(GOOD)))
    counters = trace_of(result)["counters"]
    assert result.outcome == "answered" and counters["empty_replies"] == 2 and counters["retries"] == 1


def test_endless_empty_replies_still_end_in_safe_failure(tmp_path):
    result = run(tmp_path, understand_fn=understood(), plan_fn=lambda messages, tools: reply(""))
    assert result.outcome == "safe_failure:validation_failed"
    counters = trace_of(result)["counters"]
    assert counters["empty_replies"] == 2 and counters["retries"] == 3


def test_transition_after_the_last_exercise_is_not_checked(tmp_path):
    last_zero = [item("push-up"), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None, transition_s=0)]
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(last_zero)))
    assert result.outcome == "answered" and trace_of(result)["counters"]["retries"] == 0
    middle_zero = [item("push-up", transition_s=0), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    bad = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(middle_zero), final(GOOD)))
    assert trace_of(bad)["counters"]["retries"] == 1
    assert any("transition 0" in err for e in trace_of(bad)["events"] if e["node"] == "validate" for err in e["errors"])


def test_a_disallowed_exercise_never_reaches_the_user(tmp_path):
    barbell = "barbell-back-squat"
    bad = [item("push-up"), item(barbell), item("plank", reps=None, seconds=30, tempo_s=None)]
    result = run(tmp_path, understand_fn=understood(equipment=[]),
                 plan_fn=scripted(final(bad), final(bad), final(bad)))
    assert result.outcome == "safe_failure:validation_failed" and "Barbell" not in result.answer


def test_tool_round_limit_stops_the_run(tmp_path):
    loop = lambda messages, tools: reply(calls=[("search_exercises", {"query": "x"})])
    result = run(tmp_path, understand_fn=understood(), plan_fn=loop)
    assert result.outcome == "safe_failure:tool_limit"
    assert trace_of(result)["counters"]["tool_rounds"] == 8


def test_calls_beyond_eight_in_one_round_are_refused(tmp_path):
    many = reply(calls=[("search_exercises", {"query": f"q{i}"}) for i in range(10)])
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(many, final(GOOD)))
    trace = trace_of(result)
    tool_events = [e for e in trace["events"] if e["node"] == "tool"]
    assert len(tool_events) == 10 and trace["counters"]["tool_calls"] == 8
    assert all("too many tool calls" in e["result"] for e in tool_events[8:])


def test_bad_tool_arguments_come_back_as_errors(tmp_path):
    plan_fn = scripted(reply(calls=[("check_plan", {"items": "not a list"}), ("nonexistent_tool", {})]), final(GOOD))
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    assert result.outcome == "answered"
    results = [e["result"] for e in trace_of(result)["events"] if e["node"] == "tool"]
    assert "invalid arguments" in results[0] and "unknown tool" in results[1]


def test_token_budget_is_enforced(tmp_path):
    plan_fn = scripted(reply(calls=[("search_exercises", {"query": "x"})], tokens=70_000), final(GOOD))
    result = run(tmp_path, understand_fn=understood(), plan_fn=plan_fn)
    assert result.outcome == "safe_failure:token_limit"


def test_model_outage_fails_safely(tmp_path):
    def down(messages, tools):
        raise ConnectionError("gateway down")

    result = run(tmp_path, understand_fn=understood(), plan_fn=down)
    assert result.outcome == "safe_failure:llm_error" and "unavailable" in result.answer


def test_duration_request_is_enforced(tmp_path):
    result = run(tmp_path, understand_fn=understood(body_area="upper", duration_minutes=20),
                 plan_fn=scripted(final(UPPER_ONLY), final(UPPER_ONLY), final(UPPER_ONLY)))
    assert result.outcome == "safe_failure:validation_failed"
    assert any("between 18.0 and 20" in err for e in trace_of(result)["events"] if e["node"] == "validate" for err in e["errors"])


def test_time_limit_stops_the_run_before_calling_the_planner(tmp_path, monkeypatch):
    from exerciseai import agent

    monkeypatch.setattr(agent, "MAX_RUN_SECONDS", 0)
    result = run(tmp_path, understand_fn=understood(), plan_fn=never)
    assert result.outcome == "safe_failure:time_limit" and "time limit" in result.answer


def test_a_slow_planner_ends_in_the_time_limit_not_a_hang(tmp_path, monkeypatch):
    import time

    from exerciseai import agent

    monkeypatch.setattr(agent, "MAX_RUN_SECONDS", 0.3)
    calls = []

    def slow(messages, tools):
        calls.append(1)
        time.sleep(0.2)
        return reply(calls=[("search_exercises", {"query": "x"})])

    result = run(tmp_path, understand_fn=understood(), plan_fn=slow)
    assert result.outcome == "safe_failure:time_limit" and 1 <= len(calls) < 8


def test_events_are_reported_as_they_happen_and_a_broken_listener_cannot_break_a_run(tmp_path):
    seen = []
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(GOOD)),
                 on_event=lambda event: seen.append(event["node"]))
    assert result.outcome == "answered" and seen[:2] == ["understand", "constraints"] and "validate" in seen

    def broken(event):
        raise RuntimeError("listener bug")

    again = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(GOOD)), on_event=broken)
    assert again.outcome == "answered"


def test_a_planner_that_only_searches_is_nudged_from_round_three(tmp_path):
    seen_by_planner = []

    def searching(messages, tools):
        seen_by_planner.append([m.content for m in messages if type(m).__name__ == "HumanMessage"])
        return reply(calls=[("search_exercises", {"query": "x"})]) if len(seen_by_planner) < 5 else final(GOOD)

    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=searching)
    nudges = [e for e in trace_of(result)["events"] if e["node"] == "nudge"]
    assert [e["tool_rounds"] for e in nudges] == [3, 4]  # reminded after every round until it drafts
    assert any("without drafting a plan" in text for text in seen_by_planner[-1])
    assert not any("without drafting a plan" in text for text in seen_by_planner[2])  # not before round 3


def test_no_nudge_once_the_planner_has_called_a_draft_tool(tmp_path):
    plan = [item("push-up")]
    steps = iter([reply(calls=[("estimate_duration", {"items": plan})]), reply(calls=[("search_exercises", {"query": "x"})]),
                  reply(calls=[("search_exercises", {"query": "y"})]), reply(calls=[("search_exercises", {"query": "z"})]),
                  final(GOOD)])
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=lambda m, t: next(steps))
    assert result.outcome == "answered" and not [e for e in trace_of(result)["events"] if e["node"] == "nudge"]
