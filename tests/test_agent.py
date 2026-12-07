"""Graph tests with scripted models (no network): routes, limits, retries, and safe failures."""

import json

import pytest
from langchain_core.messages import AIMessage

from exerciseai import embeddings
from exerciseai.feedback import MemoryFeedbackStore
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


def run(tmp_path, message="a workout", user="morgan", **kw):
    # morgan has no reported abilities (alex's profile caps push-ups); the store is throwaway so no state file is touched
    kw.setdefault("feedback_store", MemoryFeedbackStore())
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
    assert "shoulder, knee, lower back, upper back, whole back, arm, groin, or hip injury" in result.answer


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


def test_checked_plan_is_used_when_the_final_reply_drops_items(tmp_path):
    # the planner's check passed, then its final reply kept only one exercise (seen in E9c); no retry is spent
    plan_fn = scripted(reply(calls=[("check_plan", {"items": GOOD})]), final(UPPER_ONLY))
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    trace = trace_of(result)
    assert result.outcome == "answered" and "Bodyweight Squat" in result.answer
    assert trace["counters"]["retries"] == 0 and trace["counters"]["fallbacks"] == 1
    assert [e["node"] for e in trace["events"]].count("fallback") == 1


def test_checked_plan_is_used_when_the_final_reply_is_not_json(tmp_path):
    plan_fn = scripted(reply(calls=[("check_plan", {"items": GOOD})]), reply("here is the plan!"))
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    assert result.outcome == "answered" and "Plank" in result.answer
    assert trace_of(result)["counters"]["retries"] == 0


def test_a_plan_that_failed_its_check_is_never_the_fallback(tmp_path):
    plan_fn = scripted(reply(calls=[("check_plan", {"items": UPPER_ONLY})]), final(UPPER_ONLY), final(UPPER_ONLY), final(UPPER_ONLY))
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    assert result.outcome == "safe_failure:validation_failed"
    assert trace_of(result)["counters"]["fallbacks"] == 0


def test_a_valid_final_reply_wins_over_an_earlier_checked_plan(tmp_path):
    plan_fn = scripted(reply(calls=[("check_plan", {"items": GOOD})]), final(GOOD))
    result = run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=plan_fn)
    assert result.outcome == "answered" and trace_of(result)["counters"]["fallbacks"] == 0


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
    assert any("between 17.0 and 20" in err for e in trace_of(result)["events"] if e["node"] == "validate" for err in e["errors"])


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


# --- reported abilities and feedback -------------------------------------------------------------

def reported(exercise, signal, value=None):
    return {"exercise": exercise, "signal": signal, "value": value}


def errors_seen(result):
    return [err for e in trace_of(result)["events"] if e["node"] == "validate" for err in e["errors"]]


def test_feedback_only_message_is_stored_and_acknowledged_without_a_workout(tmp_path):
    store = MemoryFeedbackStore()
    result = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[reported("push-ups", "max_reps", 4)]),
                 plan_fn=never, feedback_store=store)
    assert result.outcome == "feedback_saved" and result.to_json()["workouts"] == []
    assert "Noted for Push-Up" in result.answer and "5-6 reps" in result.answer and "maximum of 4" in result.answer
    assert [(r.exercise_id, r.signal, r.value) for r in store.history("morgan")] == [("push-up", "max_reps", 4)]


def test_feedback_that_names_nothing_usable_is_not_stored(tmp_path):
    store = MemoryFeedbackStore()
    empty = run(tmp_path, understand_fn=understood(intent="feedback"), plan_fn=never, feedback_store=store)
    assert empty.outcome == "feedback_unclear" and "I managed 4 push-ups" in empty.answer
    unknown = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[reported("quantum teleport", "too_easy", 6)]),
                  plan_fn=never, feedback_store=store)
    assert unknown.outcome == "feedback_unclear" and "couldn't tell which exercise" in unknown.answer
    assert store.history("morgan") == []


def test_a_hold_is_recorded_in_seconds_and_hold_times_for_other_moves_are_refused(tmp_path):
    store = MemoryFeedbackStore()
    result = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[
        reported("plank", "max_reps", 20), reported("push-ups", "max_seconds", 30)]), plan_fn=never, feedback_store=store)
    assert [(r.exercise_id, r.signal) for r in store.history("morgan")] == [("plank", "max_seconds")]
    assert "25-30 seconds" in result.answer and "not hold times" in result.answer


def test_a_verdict_without_a_number_is_kept_but_says_a_number_is_needed(tmp_path):
    result = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[reported("push-ups", "too_easy")]), plan_fn=never)
    assert result.outcome == "feedback_saved" and "how many reps or seconds" in result.answer


def test_a_reported_maximum_in_a_workout_request_caps_that_exercise(tmp_path):
    store = MemoryFeedbackStore()
    too_many = [item("push-up", level="easier", reps=10), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    fixed = [item("push-up", level="easier", reps=5), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    result = run(tmp_path, understand_fn=understood(body_area="full", feedback=[reported("push-ups", "max_reps", 4)]),
                 plan_fn=scripted(final(too_many), final(fixed)), feedback_store=store)
    assert result.outcome == "answered" and trace_of(result)["counters"]["retries"] == 1
    assert any("push-up: 10 reps is outside 5-6" in err and "maximum of 4" in err for err in errors_seen(result))
    assert [r.value for r in store.history("morgan")] == [4]
    assert any("Noted for Push-Up" in p for p in result.to_json()["workouts"][0]["paragraphs"])


def test_the_planner_sees_the_range_in_its_request_context(tmp_path):
    seen = []

    def planner(messages, tools):
        seen.append(messages[1].content)
        return final(GOOD)

    run(tmp_path, understand_fn=understood(body_area="full", feedback=[reported("push-ups", "max_reps", 4)]),
        plan_fn=planner, feedback_store=MemoryFeedbackStore())
    assert "Abilities this user reported" in seen[0] and "push-up: prescribe 5-6 reps" in seen[0]
    quiet = []
    run(tmp_path, understand_fn=understood(body_area="full"),
        plan_fn=lambda m, t: (quiet.append(m[1].content), final(GOOD))[1])
    assert "Abilities this user reported" not in quiet[0]


def test_profile_test_results_are_enforced_even_without_a_message(tmp_path):
    # alex's profile says 4 push-ups
    too_many = [item("push-up", reps=10), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    fine = [item("push-up", level="easier", reps=6), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    result = run(tmp_path, user="alex", understand_fn=understood(body_area="full"), plan_fn=scripted(final(too_many), final(fine)))
    assert result.outcome == "answered" and any("push-up: 10 reps is outside 5-6" in err for err in errors_seen(result))


def test_the_final_validation_enforces_the_range_even_if_the_planner_never_called_the_tool(tmp_path):
    too_many = [item("push-up", reps=10), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    result = run(tmp_path, user="alex", understand_fn=understood(body_area="full"),
                 plan_fn=scripted(final(too_many), final(too_many), final(too_many)))
    assert result.outcome == "safe_failure:validation_failed"


def test_a_later_report_replaces_an_earlier_one_across_runs(tmp_path):
    store = MemoryFeedbackStore()
    run(tmp_path, user="alex", understand_fn=understood(intent="feedback", feedback=[reported("push-ups", "too_easy", 6)]),
        plan_fn=never, feedback_store=store)  # 6 was too easy: now 8-10, replacing the profile's 4
    old_value = [item("push-up", level="easier", reps=6), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    new_value = [item("push-up", reps=9), item("bodyweight-squat"), item("plank", reps=None, seconds=30, tempo_s=None)]
    result = run(tmp_path, user="alex", understand_fn=understood(body_area="full"),
                 plan_fn=scripted(final(old_value), final(new_value)), feedback_store=store)
    assert result.outcome == "answered"
    assert any("push-up: 6 reps is outside 8-10" in err and "6 reps was too easy" in err for err in errors_seen(result))


@pytest.mark.parametrize("minutes", [61, 90, 300])
def test_workouts_longer_than_sixty_minutes_are_refused_before_planning(tmp_path, minutes):
    result = run(tmp_path, understand_fn=understood(duration_minutes=minutes), plan_fn=never)
    assert result.outcome == "refused:duration_too_long" and "60 minutes" in result.answer


def test_a_sixty_minute_request_is_planned_not_refused(tmp_path):
    result = run(tmp_path, understand_fn=understood(duration_minutes=60),
                 plan_fn=scripted(final(GOOD), final(GOOD), final(GOOD)))
    assert result.outcome == "safe_failure:validation_failed"  # it reached the planner; the short plan misses the window


def _remember_plan(store, *entries):
    from exerciseai.feedback import PlanEntry

    store.save_plan("morgan", [PlanEntry(*e) if not isinstance(e, PlanEntry) else e for e in entries])


def test_sets_done_is_turned_into_reps_per_set_from_the_last_plan(tmp_path):
    store = MemoryFeedbackStore()
    _remember_plan(store, ("push-up", 3, 10))
    mention = {**reported("push-ups", "too_hard"), "sets_done": 2}
    result = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[mention]), plan_fn=never, feedback_store=store)
    assert [(r.exercise_id, r.signal, r.value) for r in store.history("morgan")] == [("push-up", "too_hard", 6.7)]
    assert "20 of your 30 reps (3 sets of 10) is about 7 reps per set" in result.answer and "4-6 reps" in result.answer


def test_total_done_out_of_the_prescribed_total_is_divided_across_the_sets(tmp_path):
    store = MemoryFeedbackStore()
    _remember_plan(store, ("push-up", 3, 10))
    mention = {**reported("push-ups", "too_hard"), "total_done": 20}
    result = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[mention]), plan_fn=never, feedback_store=store)
    assert store.history("morgan")[0].value == 6.7 and "4-6 reps" in result.answer


def test_sets_without_a_remembered_plan_or_for_a_timed_move_asks_for_the_numbers(tmp_path):
    store = MemoryFeedbackStore()
    mention = {**reported("push-ups", "too_hard"), "sets_done": 2}
    none = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[mention]), plan_fn=never, feedback_store=store)
    assert store.history("morgan") == [] and "don't have your last workout" in none.answer
    _remember_plan(store, ("plank", 2, None, 30))
    timed = run(tmp_path, understand_fn=understood(intent="feedback", feedback=[{**reported("plank", "too_hard"), "sets_done": 1}]),
                plan_fn=never, feedback_store=store)
    assert store.history("morgan") == [] and "how many seconds" in timed.answer


def test_an_answered_workout_is_remembered_for_later_feedback(tmp_path):
    store = MemoryFeedbackStore()
    run(tmp_path, understand_fn=understood(body_area="full"), plan_fn=scripted(final(GOOD)), feedback_store=store)
    assert {(e.exercise_id, e.sets, e.reps) for e in store.last_plan("morgan")} >= {("push-up", 2, 10)}


def test_an_identical_repeated_check_is_called_out_to_the_planner(tmp_path):
    same = {"items": [item("push-up")]}
    result = run(tmp_path, understand_fn=understood(body_area="upper"),
                 plan_fn=scripted(reply(calls=[("check_plan", same)]), reply(calls=[("check_plan", same)]), final([item("push-up")])))
    events = trace_of(result)["events"]
    assert [e["tool"] for e in events if e["node"] == "repeat"] == ["check_plan"]


def test_longer_workouts_get_more_rounds_and_tokens():
    from exerciseai.agent import MAX_RUN_TOKENS, MAX_TOOL_ROUNDS, run_limits

    assert run_limits(None) == run_limits(10) == run_limits(20) == (MAX_TOOL_ROUNDS, MAX_RUN_TOKENS)
    short, mid, long = run_limits(30), run_limits(45), run_limits(60)
    assert short[0] == MAX_TOOL_ROUNDS and mid[0] == MAX_TOOL_ROUNDS + 2 and long[0] == MAX_TOOL_ROUNDS + 4
    assert MAX_RUN_TOKENS < short[1] < mid[1] < long[1] == 120_000


def test_no_trace_is_written_when_trace_dir_is_none(tmp_path):
    result = run_agent("morgan", "a workout", trace_dir=None, feedback_store=MemoryFeedbackStore(),
                       understand_fn=understood(intent="timer"))
    assert result.outcome == "refused:timer" and result.trace_path is None and not list(tmp_path.iterdir())
