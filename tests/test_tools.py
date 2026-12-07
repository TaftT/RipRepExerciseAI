"""Tests for the plan checker and the five tools (no network: the query embedding is faked)."""

import json

import pytest

from exerciseai import corpus, embeddings, prescription
from exerciseai.filters import make_constraints, make_injury
from exerciseai.plan_check import check_plan
from exerciseai.prescription import Item
from exerciseai.profile import load_profile
from exerciseai.request import build_constraints
from exerciseai.tools import make_tools
from exerciseai.understand import Understanding


@pytest.fixture(autouse=True)
def fake_query_embedding(monkeypatch):
    monkeypatch.setattr(embeddings, "embed_query", lambda query: [0.1] * embeddings.DIMENSIONS)


def known():
    return {corpus.equipment(e) for e in corpus.load_exercises()}


def resolve(profile_id="alex", **understood):
    profile = load_profile(profile_id)
    return profile, build_constraints(profile, Understanding(intent="workout", **understood), known())


def tool_map(profile, resolved):
    return {t.name: t for t in make_tools(resolved, profile)}


def call(tool, **kwargs):
    return json.loads(tool.invoke(kwargs))


def plan_item(exercise_id, section="main", level="default", sets=2, reps=10, tempo_s=4, **kw):
    return {"exercise_id": exercise_id, "section": section, "level": level, "sets": sets, "reps": reps,
            "tempo_s": tempo_s, "rest_s": 60, "transition_s": 30, **kw}


def full_body_exercise():
    return next(e["id"] for e in corpus.load_exercises()
                if e["body_part"] == "full_body" and not e.get("equipment") and e.get("difficulty") == "beginner")


def test_five_tools_and_no_constraint_arguments():
    profile, resolved = resolve()
    tools = make_tools(resolved, profile)
    assert [t.name for t in tools] == ["search_exercises", "get_exercise_details", "estimate_duration", "calculate_calories", "check_plan"]
    exposed = {name for t in tools for name in t.args_schema.model_json_schema()["properties"]}
    assert not exposed & {"constraints", "weight_kg", "equipment", "injuries", "difficulties", "duration_minutes"}


def test_search_only_returns_allowed_exercises():
    profile, resolved = resolve(body_area="upper", injuries=[{"area": "shoulder", "level": "avoid"}])
    result = call(tool_map(profile, resolved)["search_exercises"], query="press", top_k=15)
    assert 0 < len(result["results"]) <= 15
    facts = prescription.facts()
    assert all(resolved.constraints.allows(corpus.metadata(facts[r["id"]])) for r in result["results"])


def test_search_narrowing_but_not_widening():
    profile, resolved = resolve(body_area="upper")
    search = tool_map(profile, resolved)["search_exercises"]
    narrowed = call(search, query="strength", body_part="chest", top_k=5)
    assert narrowed["results"] and {r["body_part"] for r in narrowed["results"]} == {"chest"}
    assert "error" in call(search, query="squat", body_part="upper_legs")
    assert len(call(search, query="x" * 5000, top_k=999)["results"]) <= 15


def test_search_failure_is_returned_not_raised(monkeypatch):
    def broken(*a, **k):
        raise ConnectionError("down")

    monkeypatch.setattr("exerciseai.store.search", broken)
    profile, resolved = resolve()
    assert "error" in call(tool_map(profile, resolved)["search_exercises"], query="squat")


def test_details_respect_constraints():
    profile, resolved = resolve("alex", equipment=[])  # no equipment today
    details = tool_map(profile, resolved)["get_exercise_details"]
    assert call(details, exercise_id="push-up")["instructions"]
    barbell = next(e["id"] for e in corpus.load_exercises() if e.get("equipment") == "barbell" and e.get("difficulty") == "beginner")
    assert "not available" in call(details, exercise_id=barbell)["error"]
    assert "error" in call(details, exercise_id="nope")


def test_duration_and_calories_tools():
    profile, resolved = resolve()
    tools = tool_map(profile, resolved)
    plan = [plan_item("push-up", sets=3, tempo_s=4)]
    timing = call(tools["estimate_duration"], items=plan)
    assert timing["minutes"] == 4.0 and timing["minutes_at_3s_per_rep"] == 3.5 and timing["errors"] == []
    assert call(tools["estimate_duration"], items=[plan_item("nope")])["errors"]
    calories = call(tools["calculate_calories"], items=plan)  # push-up MET 5.0, 70 kg, 120 s of work
    assert calories["total_kcal"] == pytest.approx(5.0 * 70 * 120 / 3600, abs=0.1)


def test_check_plan_passes_a_good_full_body_plan():
    profile, resolved = resolve(duration_minutes=None)
    plan = [plan_item("push-up"), plan_item("bodyweight-squat"), plan_item("plank", level="default", reps=None, seconds=30, tempo_s=None)]
    result = call(tool_map(profile, resolved)["check_plan"], items=plan)
    assert result["ok"], result["errors"]
    assert "final answer" in result["next"]


def test_check_plan_only_says_to_finish_when_the_plan_passed():
    profile, resolved = resolve(duration_minutes=None)
    result = call(tool_map(profile, resolved)["check_plan"], items=[plan_item("push-up")])
    assert not result["ok"] and "next" not in result


def test_check_plan_catches_each_rule():
    constraints, _ = make_constraints(equipment=[], known_equipment=known())
    upper_only = [Item("push-up", "default", 2, reps=10, tempo_s=4)]
    assert any("lower" in e and "core" in e for e in check_plan(upper_only, constraints).errors)
    assert check_plan(upper_only, constraints, body_area="upper").ok
    barbell = next(e["id"] for e in corpus.load_exercises() if e.get("equipment") == "barbell" and e.get("difficulty") == "beginner")
    assert any("barbell" in e for e in check_plan([Item(barbell, "default", 2, reps=10)], constraints, body_area="upper").errors)
    assert any("main block" in e for e in check_plan([Item("push-up", "default", 2, reps=10, section="warmup")], constraints, body_area="upper").errors)
    assert any("outside" in e for e in check_plan([Item("push-up", "easier", 2, reps=10)], constraints, body_area="upper").errors)
    slow = check_plan(upper_only, constraints, duration_minutes=20, body_area="upper")
    assert any("between 17.0 and 20" in e for e in slow.errors)  # the plan lasts 2.33 minutes (80 s of work + 60 s of rest)


def test_check_plan_duration_window_and_sensitivity():
    constraints, _ = make_constraints(equipment=[], known_equipment=known())
    plan = [Item("push-up", "default", 3, reps=10, tempo_s=4, rest_s=60)]  # exactly 4.0 minutes
    ok = check_plan(plan, constraints, duration_minutes=4, body_area="upper")
    assert ok.ok and (ok.minutes, ok.minutes_at_3s, ok.minutes_at_5s) == (4.0, 3.5, 4.5)
    assert not check_plan(plan, constraints, duration_minutes=5, body_area="upper").ok  # 4.0 < 4.25 (85% of 5)
    assert not check_plan(plan, constraints, duration_minutes=3, body_area="upper").ok  # 4.0 > 3


def test_duration_help_reports_the_gap_and_what_each_lever_changes():
    from exerciseai.plan_check import duration_help

    plan = [Item("push-up", "default", 2, reps=10, tempo_s=4, rest_s=60)]  # 80 s of work + 60 s of rest = 140 s
    helped = duration_help(plan, 4)  # window 216-240 s, middle 228 s
    assert helped["gap_s"] == 88 and helped["target_minutes"] == 3.8
    lever = helped["levers"][0]
    assert lever["id"] == "push-up"
    assert lever["one_more_set_s"] == 100  # 3 sets: 120 s of work + 120 s of rest = 240 s
    assert lever["one_fewer_set_s"] == -100  # 1 set: 40 s
    assert lever["one_more_rep_s"] == 8  # 2 sets x 1 rep x 4 s
    assert helped["ten_more_seconds_of_every_rest_s"] == 10 and helped["ten_more_seconds_of_every_transition_s"] == 0
    # applying the suggested lever really lands in the window
    assert duration_help([Item("push-up", "default", 3, reps=10, tempo_s=4, rest_s=60)], 4) is None


def test_ways_to_fit_finds_valid_edits_and_says_nothing_when_there_are_none():
    from exerciseai.plan_check import ways_to_fit
    from exerciseai.prescription import estimate_duration, validate_plan

    plan = [Item("bodyweight-squat", "default", 1, reps=12, tempo_s=4, rest_s=30, transition_s=20),
            Item("knee-push-ups", "default", 1, reps=10, tempo_s=4, rest_s=30, transition_s=20),
            Item("plank", "default", 1, seconds=45, transition_s=20)]
    assert round(estimate_duration(plan)["minutes"], 2) == 2.88  # 133 s of work + 40 s of transitions
    fits = ways_to_fit(plan, 4)  # window 216-240 s
    # by hand: every transition at 45 s gives 133 + 90 = 223 s = 3.72 min; no single plank or rep edit stays valid
    assert {"edit": "every transition_s except the last -> 45", "new_minutes": 3.72} in fits
    assert all(3.6 <= f["new_minutes"] <= 4.0 for f in fits)
    # ways_to_fit only searches (duration_help decides whether help is needed), and an impossible window gives nothing
    assert ways_to_fit([Item("push-up", "default", 1, reps=10, tempo_s=4)], 60) == []
    assert validate_plan(plan) == []


def test_duration_help_stops_offering_sets_beyond_the_limits():
    from exerciseai.plan_check import duration_help

    full = [Item("push-up", "default", 3, reps=10, tempo_s=4, rest_s=60)]
    lever = duration_help(full, 8)["levers"][0]  # 240 s is far below the 8-minute window
    assert "one_more_set_s" not in lever and lever["one_fewer_set_s"] < 0
    assert "one_more_set_s" in duration_help(full, 8, asked_harder=True)["levers"][0]
    hold = [Item("plank", "default", 1, seconds=30)]
    assert duration_help(hold, 4)["levers"][0]["five_more_seconds_s"] == 5


def test_tools_return_duration_help_only_when_outside_the_window():
    profile, resolved = resolve(duration_minutes=4)
    tools = tool_map(profile, resolved)
    short = [plan_item("push-up", sets=2, tempo_s=4)]
    for name in ("estimate_duration", "check_plan"):
        result = call(tools[name], items=short)
        assert result["duration_help"]["gap_s"] == 88, name
    inside = [plan_item("push-up", sets=3, tempo_s=4)]  # exactly 4.0 minutes
    for name in ("estimate_duration", "check_plan"):
        assert "duration_help" not in call(tools[name], items=inside), name
    error = call(tools["check_plan"], items=short)["errors"]
    assert any("+88 s" in e for e in error)
    _, no_time = resolve(duration_minutes=None)
    assert "duration_help" not in call(tool_map(profile, no_time)["estimate_duration"], items=short)


def test_a_search_that_mostly_repeats_earlier_results_tells_the_planner_to_stop_searching():
    profile, resolved = resolve()
    search = tool_map(profile, resolved)["search_exercises"]
    seen, flagged = set(), []
    for query, top_k in [("push up", 8), ("push up", 8), ("push up", 15), ("squat", 8), ("plank", 8), ("push up", 8)]:
        answer = call(search, query=query, top_k=top_k)
        ids = [r["id"] for r in answer["results"]]
        fresh = len([i for i in ids if i not in seen])
        assert ("note" in answer) == (fresh * 2 < len(ids)), (query, fresh, len(ids))  # the rule: fewer than half new
        if "note" in answer:
            assert f"only {fresh} of these {len(ids)}" in answer["note"] and "draft the plan" in answer["note"]
            flagged.append(query)
        seen.update(ids)
    assert flagged[:2] == ["push up", "push up"]  # the repeat, and the wider search that is mostly repeats
    _, fresh_run = resolve()
    assert "note" not in call(tool_map(profile, fresh_run)["search_exercises"], query="push up")  # each run starts fresh


def test_search_results_are_trimmed_to_what_the_planner_needs():
    profile, resolved = resolve()
    row = call(tool_map(profile, resolved)["search_exercises"], query="push up")["results"][0]
    assert set(row) == {"id", "name", "body_part", "equipment", "difficulty", "static_hold", "one_sided"}


def test_full_body_tagged_exercise_counts_for_every_group():
    constraints, _ = make_constraints(equipment=[], known_equipment=known())
    item = Item(full_body_exercise(), "default", 2, reps=10)
    assert check_plan([item], constraints, body_area="full").ok


def test_injury_rules_apply_inside_check_plan():
    constraints, _ = make_constraints(equipment=[], injuries=[make_injury("shoulder", "avoid")], known_equipment=known())
    deltoid = next(e["id"] for e in corpus.load_exercises()
                   if "anterior_deltoid" in e.get("primary_muscles", []) and not e.get("equipment") and e.get("difficulty") == "beginner")
    errors = check_plan([Item(deltoid, "default", 2, reps=10)], constraints, body_area="upper").errors
    assert any("loads the shoulder" in e for e in errors)


def test_duplicates_allowed_and_one_sided_listing_warns():
    constraints, _ = make_constraints(equipment=[], known_equipment=known())
    twice = [Item("push-up", "default", 2, reps=10), Item("push-up", "default", 2, reps=10)]
    result = check_plan(twice, constraints, body_area="upper")
    assert result.ok and not result.warnings
    one_sided = next(e["id"] for e in corpus.load_exercises()
                     if e.get("is_unilateral") and not e.get("equipment") and e.get("force_type") != "static" and e.get("difficulty") == "beginner")
    both = [Item(one_sided, "default", 2, reps=10), Item(one_sided, "default", 2, reps=10)]
    assert check_plan(both, constraints, body_area="full").warnings


def test_item_with_neither_reps_nor_seconds_gives_an_error_not_a_crash():
    # Found in a live run: the model sent an item with reps and seconds both null.
    profile, resolved = resolve(duration_minutes=15)
    tools = tool_map(profile, resolved)
    plan = [plan_item("push-up"), plan_item("bodyweight-squat", reps=None, seconds=None)]
    for name in ("check_plan", "estimate_duration", "calculate_calories"):
        result = call(tools[name], items=plan)
        assert "error" not in result, name
        errors = result["errors"]
        assert any("exactly one of reps or seconds" in e for e in errors), name


def _long_plan(count, sets=3, reps=10):
    constraints, _ = make_constraints(equipment=[], known_equipment=known())
    facts = prescription.facts()
    items = []
    for exercise_id, fact in facts.items():
        if len(items) == count:
            break
        if corpus.equipment(fact) != "bodyweight" or fact.get("difficulty") != "beginner" or fact.get("force_type") == "static":
            continue
        if fact.get("is_unilateral") or not constraints.allows(corpus.metadata(fact)):
            continue
        items.append(Item(exercise_id, "default", sets, reps=reps, tempo_s=4, rest_s=45, transition_s=30))
    return constraints, items


@pytest.mark.parametrize("minutes", [30, 45, 60])
def test_check_plan_passes_a_long_workout_sized_by_the_prompt_rule(minutes):
    constraints, _ = _long_plan(1)
    probe = _long_plan(40)[1]
    chosen = []
    for item in probe:
        if prescription.estimate_duration(chosen + [item])["total_s"] > minutes * 60:
            break
        chosen.append(item)
    result = check_plan(chosen, constraints, duration_minutes=minutes, body_area="upper")
    assert not any("total time" in e for e in result.errors), result.errors
    assert minutes * 0.85 <= result.minutes <= minutes
    assert len(chosen) >= minutes // 5  # a long workout needs many exercises, not a few with more sets


def test_a_few_exercises_cannot_fill_sixty_minutes():
    constraints, items = _long_plan(4, sets=4)
    result = check_plan(items, constraints, duration_minutes=60, body_area="upper")
    assert any("total time" in e for e in result.errors)


def test_duration_help_says_how_many_exercises_to_add_when_no_single_edit_fits():
    from exerciseai.plan_check import duration_help

    plan = [Item("push-up", "default", 3, reps=12, tempo_s=4, rest_s=45, transition_s=30) for _ in range(4)]
    helped = duration_help(plan, 60)
    assert helped["ways_to_fit"] == [] and helped["gap_s"] > 0
    change = helped["change_exercise_count"]
    assert change["add"] >= 8 and "remove" not in change and change["each_takes_about_s"] > 150
    too_long = duration_help(plan * 5, 10)
    assert too_long["change_exercise_count"]["remove"] >= 1


def test_duration_help_has_no_exercise_count_when_a_single_edit_fits():
    from exerciseai.plan_check import duration_help

    plan = [Item("push-up", "default", 2, reps=10, tempo_s=4, rest_s=60)]
    assert "change_exercise_count" not in duration_help(plan, 4)


def test_a_failed_search_is_logged_with_its_kind_only(monkeypatch, caplog):
    import logging

    def broken(*args, **kwargs):
        raise TimeoutError("connection details that must not be logged")

    monkeypatch.setattr("exerciseai.store.search", broken)
    profile, resolved = resolve()
    with caplog.at_level(logging.WARNING, logger="exerciseai"):
        call(tool_map(profile, resolved)["search_exercises"], query="squat")
    line = caplog.records[-1].getMessage()
    assert "where=search" in line and "error=TimeoutError" in line and "connection details" not in line
