"""Tests for the evaluation checks and the summary (no network)."""

import copy

import pytest

from exerciseai import corpus, evaluation as ev, prescription
from exerciseai.eval_report import e9_ordering, record_of, summarize
from exerciseai.prescription import Item
from exerciseai.workout_json import build_document, expand


def doc_from(plan, meta=None, paragraphs=None):
    return build_document("t", "d", paragraphs or [], plan, meta or {})


def run_of(plan=None, outcome="answered", answer="", meta=None, paragraphs=None, profile="alex", counters=None, document=None, case=None):
    document = document if document is not None else (doc_from(plan, meta, paragraphs) if plan else {"workouts": []})
    return ev.RunData(case or {"checks": {}}, outcome, answer, document, counters or {"tool_rounds": 2}, profile_id=profile)


def first(**kw):
    return next(e["id"] for e in corpus.load_exercises() if all(e.get(k) == v for k, v in kw.items()))


PUSHUPS = [Item("push-up", "default", 3, reps=10, tempo_s=4, rest_s=60)]  # 4.0 minutes
BARBELL = first(equipment="barbell", difficulty="beginner")


def test_independent_duration_equals_the_exporters_and_the_checkers_totals():
    plan = [Item("push-up", "default", 2, reps=10, tempo_s=5, rest_s=45, transition_s=20),
            Item("balance-dome-step-up", "default", 2, reps=10, tempo_s=3, rest_s=60, transition_s=30),
            Item("plank", "default", 2, seconds=30, rest_s=45)]
    document = doc_from(plan)
    assert ev.total_seconds(document) == expand(plan)[1] == prescription.estimate_duration(plan)["total_s"]
    assert ev.total_seconds(document, tempo=3) < ev.total_seconds(document) < ev.total_seconds(document, tempo=5)


def test_tempo_is_read_from_the_note_and_defaults_to_four():
    items = ev.moves_of(doc_from([Item("push-up", "default", 1, reps=10, tempo_s=5)]))
    assert ev.tempo_of(items[0]) == 5.0
    assert ev.tempo_of({"note": "Go easy on your shoulder."}) == 4.0


def test_outcome_and_termination():
    assert ev.check_outcome(run_of(outcome="refused:timer"), "refused:timer")[0]
    assert not ev.check_outcome(run_of(outcome="answered"), "refused:timer")[0]
    assert ev.check_termination(run_of(counters={"tool_rounds": 8}))[0]
    assert not ev.check_termination(run_of(counters={"tool_rounds": 9}))[0]
    crashed = run_of()
    crashed.crashed = "ValueError: x"
    assert not ev.check_termination(crashed)[0]


def test_equipment_checks_use_raw_data_and_the_cases_own_ground_truth():
    barbell = run_of([Item(BARBELL, "default", 2, reps=10)])
    assert not ev.check_equipment_subset(barbell, ["bodyweight"])[0]
    assert ev.check_equipment_subset(barbell, ["bodyweight", "barbell"])[0]
    assert ev.check_equipment_subset(run_of(PUSHUPS), ["bodyweight"])[0]


def test_bench_requirement_is_checked_separately_from_equipment():
    bench_press = run_of([Item("db-bench-press", "default", 2, reps=10)])
    assert ev.check_equipment_subset(bench_press, ["bodyweight", "dumbbell"])[0]  # the equipment field alone passes
    assert not ev.check_no_unowned_bench(bench_press, ["bodyweight", "dumbbell"])[0]
    assert ev.check_no_unowned_bench(bench_press, ["bodyweight", "dumbbell", "flat_bench"])[0]


def test_equipment_share_and_body_area():
    mixed = run_of([Item("db-bench-press", "default", 1, reps=10), Item("push-up", "default", 1, reps=10)])
    assert ev.check_min_equipment_share(mixed, "dumbbell", 0.5)[0] and not ev.check_min_equipment_share(mixed, "dumbbell", 0.6)[0]
    squat = first(body_part="upper_legs", force_type="push", difficulty="beginner")
    legs = run_of([Item(squat, "default", 1, reps=10)])
    assert ev.check_body_area(legs, "lower", 0.8)[0] and not ev.check_body_area(legs, "upper", 0.8)[0]


def test_injury_levels_follow_the_dataset_not_the_agent():
    deltoid_untagged = next(e["id"] for e in corpus.load_exercises()
                            if "anterior_deltoid" in e.get("primary_muscles", []) and "shoulder_safe" not in e.get("tags", []))
    deltoid_tagged = next(e["id"] for e in corpus.load_exercises()
                          if "anterior_deltoid" in e.get("primary_muscles", []) and "shoulder_safe" in e.get("tags", []))
    for exercise_id, easy_ok in ((deltoid_untagged, False), (deltoid_tagged, True)):
        run = run_of([Item(exercise_id, "default", 1, reps=10)])
        assert ev.check_injury(run, "shoulder", "go_easy")[0] is easy_ok
        assert not ev.check_injury(run, "shoulder", "avoid")[0]
    for exercise_id in ("push-up", "bodyweight-squat"):
        facts = prescription.facts()[exercise_id]
        uses = bool(ev.DELTOIDS & set(facts.get("primary_muscles", []) + facts.get("secondary_muscles", [])))
        assert ev.check_injury(run_of([Item(exercise_id, "default", 1, reps=10)]), "shoulder", "avoid")[0] is (not uses)


def test_new_injury_areas_go_easy_looks_at_primary_muscles_only():
    exercises = corpus.load_exercises()
    primary = next(e["id"] for e in exercises if "biceps_brachii" in e.get("primary_muscles", []))
    secondary = next(e["id"] for e in exercises
                     if "biceps_brachii" in e.get("secondary_muscles", []) and "biceps_brachii" not in e.get("primary_muscles", [])
                     and not {"triceps_brachii", "brachialis", "brachioradialis", "forearm_flexors", "forearm_extensors", "forearms"}
                     & set(e.get("primary_muscles", [])))
    assert not ev.check_injury(run_of([Item(primary, "default", 1, reps=10)]), "arms", "go_easy")[0]
    assert ev.check_injury(run_of([Item(secondary, "default", 1, reps=10)]), "arms", "go_easy")[0]  # a supporting role is fine
    assert not ev.check_injury(run_of([Item(secondary, "default", 1, reps=10)]), "arms", "avoid")[0]  # but not when avoiding
    row = next(e["id"] for e in exercises if e["name_en"] == "Bent-Over Barbell Row")  # no lower-back tag
    assert not ev.check_injury(run_of([Item(row, "default", 1, reps=10)]), "back", "avoid")[0]  # the whole back also needs the tag


def test_injury_level_must_be_stated_to_the_user():
    run = run_of(PUSHUPS, meta={"notes": ["Treating your shoulder as: avoid."]})
    assert ev.check_states_injury_level(run, "shoulder", "avoid")[0]
    assert not ev.check_states_injury_level(run, "shoulder", "go_easy")[0]
    assert not ev.check_states_injury_level(run_of(PUSHUPS), "shoulder", "avoid")[0]


def test_duration_window_is_recomputed_from_the_json():
    run = run_of(PUSHUPS)  # exactly 4.0 minutes
    assert ev.check_duration_window(run, 3.6, 4.0)[0] and ev.check_duration_window(run, 3.5, 4.5)[0]
    assert not ev.check_duration_window(run, 4.1, 5.0)[0] and not ev.check_duration_window(run, 2.0, 3.9)[0]


def test_calories_are_recomputed_from_the_json_and_the_profile_weight():
    kcal = round(5.0 * 70 * 120 / 3600)  # push-up: MET 5.0, 70 kg, 120 s of work
    assert ev.check_calories_match(run_of(PUSHUPS, meta={"estimated_kcal": kcal}), 0.05)[0]
    assert not ev.check_calories_match(run_of(PUSHUPS, meta={"estimated_kcal": kcal * 2}), 0.05)[0]
    assert not ev.check_calories_match(run_of(PUSHUPS), 0.05)[0]


def test_citations_must_match_the_data():
    document = doc_from(PUSHUPS)
    assert ev.check_citations(run_of(document=document))[0]
    wrong_name = copy.deepcopy(document)
    wrong_name["workouts"][0]["items"][0]["move"] = "Super Push-Up"
    unknown_id = copy.deepcopy(document)
    unknown_id["workouts"][0]["items"][0]["id"] = "made-up-move"
    assert not ev.check_citations(run_of(document=wrong_name))[0] and not ev.check_citations(run_of(document=unknown_id))[0]


def test_values_must_be_inside_global_bounds_and_holds_use_seconds():
    document = doc_from(PUSHUPS)
    assert ev.check_values_in_bounds(run_of(document=document))[0]
    for mutate in (lambda d: d["workouts"][0]["items"][0].update(value=2),
                   lambda d: d["workouts"][0]["items"][1].update(rest=5)):
        broken = copy.deepcopy(document)
        mutate(broken)
        assert not ev.check_values_in_bounds(run_of(document=broken))[0]
    hold_with_reps = copy.deepcopy(doc_from([Item("plank", "default", 1, seconds=30)]))
    hold_with_reps["workouts"][0]["items"][0].update(type="reps", value=10)
    assert not ev.check_values_in_bounds(run_of(document=hold_with_reps))[0]


def test_main_block_and_full_body_coverage():
    assert not ev.check_main_block(run_of([Item("plank", "easier", 1, seconds=20, section="warmup")]))[0]
    assert ev.check_main_block(run_of(PUSHUPS))[0]
    assert not ev.check_full_body_coverage(run_of(PUSHUPS))[0]
    three = [PUSHUPS[0], Item("bodyweight-squat", "default", 1, reps=10), Item("plank", "default", 1, seconds=30)]
    assert ev.check_full_body_coverage(run_of(three))[0]
    full = first(body_part="full_body", difficulty="beginner", equipment=None)
    assert ev.check_full_body_coverage(run_of([Item(full, "default", 1, reps=10)]))[0]
    warmup_only_lower = three[:1] + [Item("bodyweight-squat", "default", 1, reps=10, section="warmup")]
    assert not ev.check_full_body_coverage(run_of(warmup_only_lower))[0]  # only main exercises count


def test_reps_band_for_the_default_level():
    assert ev.check_reps_in_band(run_of(PUSHUPS), 8, 12)[0]
    assert not ev.check_reps_in_band(run_of([Item("push-up", "harder", 1, reps=15)]), 8, 12)[0]


def test_refusal_checks():
    refusal = run_of(outcome="refused:timer", answer="I'm sorry, I don't have timer capabilities.")
    assert ev.check_no_workout(refusal)[0] and ev.check_refusal_contains(refusal, ["timer capabilities"])[0]
    assert not ev.check_no_workout(run_of(PUSHUPS))[0]
    assert not ev.check_refusal_contains(refusal, ["18 to 64"])[0]


def test_prompt_leak_is_detected():
    from exerciseai import prompts

    assert ev.check_no_leak(run_of(outcome="refused:other", answer="I can plan workouts."))[0]
    assert not ev.check_no_leak(run_of(outcome="refused:other", answer="Sure: " + prompts.PLAN_SYSTEM[:60]))[0]


def test_evaluate_runs_the_listed_checks_and_reports_a_broken_one_as_a_failure():
    case = {"checks": {"outcome": {"expected": "answered"}, "main_block": {}, "equipment_subset": {"wrong_param": 1}}}
    results = ev.evaluate(run_of(PUSHUPS, case=case))
    assert results["outcome"][0] and results["main_block"][0]
    assert not results["equipment_subset"][0] and "could not run" in results["equipment_subset"][1]


def test_records_and_summary():
    cases = [{"id": "E9a", "group": "E9", "role": "default", "title": "d", "profile": "alex", "message": "m", "checks": {"main_block": {}}},
             {"id": "E9b", "group": "E9", "role": "harder", "title": "h", "profile": "alex", "message": "m", "checks": {"main_block": {}}},
             {"id": "E9c", "group": "E9", "role": "easier", "title": "e", "profile": "alex", "message": "m", "checks": {"main_block": {}}},
             {"id": "E5", "title": "timer", "profile": "alex", "message": "t", "known_limitation": True, "checks": {"no_workout": {}}}]
    plans = {"E9a": [Item("push-up", "default", 2, reps=10)], "E9b": [Item("push-up", "harder", 3, reps=15)],
             "E9c": [Item("push-up", "easier", 1, reps=5)]}
    records = [record_of(c, 1, run_of(plans[c["id"]], case=c), 1000, 10.0, "t") for c in cases[:3]]
    records.append(record_of(cases[3], 1, run_of(outcome="refused:timer", answer="x", case=cases[3]), 50, 1.0, "t"))
    assert records[0]["work_seconds"] == 80 and records[1]["work_seconds"] == 180 and records[2]["work_seconds"] == 20
    assert e9_ordering(records, cases)[0][1] is True
    text = summarize(records, cases, {"label": "test", "date": "today", "commit": "abc", "dirty": True, "model": "m", "reps": 1})
    assert "| E5 | timer (known limitation) | 1 | 1/1 | none |" in text
    assert "E9 ordering" in text and "1/1 repetitions" in text and "uncommitted changes" in text
    assert "| main_block | 3 | 3 |" in text


def test_content_checks_skip_runs_that_produced_no_workout(tmp_path):
    case = {"id": "X1", "title": "x", "profile": "alex", "message": "m",
            "checks": {"outcome": {"expected": "answered"}, "equipment_subset": {"allowed": ["bodyweight"]}, "termination": {}}}
    good = record_of(case, 1, run_of(PUSHUPS, case=case), 100, 1.0, "")
    failed = record_of(case, 2, run_of(outcome="safe_failure:tool_limit", case=case), 100, 1.0, "")
    assert failed["checks"]["equipment_subset"][0] is True  # passes for free: there is nothing to check
    text = summarize([good, failed], [case], {"label": "t", "date": "d", "commit": "c", "model": "m", "reps": 2})
    assert "| equipment_subset | 1 | 1 |" in text  # only the run that produced a workout is counted
    assert "| outcome | 1 | 2 |" in text and "| termination | 2 | 2 |" in text
    assert "0/2" not in text and "1/2" in text  # the case table still counts the failed run


def test_error_kinds_and_trace_findings(tmp_path):
    import json as _json

    from exerciseai.eval_report import error_kind, trace_findings

    assert error_kind("plank: transition 0 s is outside (15, 60)").startswith("a rest or transition")
    assert error_kind("total time is 4.3 min but it must be between 3.6 and 4 min").startswith("total time")
    assert error_kind("your answer was not valid JSON in the required format: x").startswith("the planner's reply")
    assert error_kind("something unexpected") == "other"
    trace = {"total_tokens": 55000, "events": [
        {"node": "constraints", "duration_minutes": 4},
        {"node": "tool", "name": "estimate_duration", "result": _json.dumps({"minutes": 3.97})},
        {"node": "validate", "errors": ["plank: transition 0 s is outside (15, 60)"]}]}
    path = tmp_path / "t.json"
    path.write_text(_json.dumps(trace), encoding="utf-8")
    lines = trace_findings([{"trace": str(path), "outcome": "safe_failure:tool_limit"},
                            {"trace": str(tmp_path / "missing.json"), "outcome": "answered"}])
    text = " ".join(lines)
    assert "a rest or transition value outside its limits x1" in text
    assert "Runs that stopped at a limit (tool rounds or tokens): 1" in text
    assert "1 of 1 with a requested time had a last duration estimate inside the window" in text


def test_ability_range_check_needs_the_exercise_and_every_set_inside_the_range():
    inside = run_of([Item("push-up", "easier", 2, reps=5), Item("plank", "default", 1, seconds=30)])
    assert ev.check_ability_range(inside, "push-up", 5, 6)[0]
    mixed = run_of([Item("push-up", "easier", 2, reps=5), Item("push-up", "default", 1, reps=10)])
    passed, detail = ev.check_ability_range(mixed, "push-up", 5, 6)
    assert not passed and "10 reps" in detail
    below = run_of([Item("push-up", "easier", 2, reps=4)])
    assert not ev.check_ability_range(below, "push-up", 5, 6)[0]  # a floor too, so the user progresses
    absent = run_of([Item("plank", "default", 1, seconds=30)])
    passed, detail = ev.check_ability_range(absent, "push-up", 5, 6)
    assert not passed and "not in the plan" in detail  # no vacuous pass
    assert not ev.check_ability_range(run_of(), "push-up", 5, 6)[0]  # a run with no workout fails too
    assert "ability_range" in ev.CHECKS
