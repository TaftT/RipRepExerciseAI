import json
from pathlib import Path

from exerciseai.edit import draft_from_json
from exerciseai.edit_eval import build_workout, check_added_section, check_corpus_only, check_kept, check_minutes
from exerciseai.evaluation import RunData

CASES = json.loads((Path(__file__).resolve().parent.parent / "eval" / "edit_cases.json").read_text(encoding="utf-8"))


def run_for(case, items):
    case = {**case, "workout": build_workout(case)}
    return RunData(case, "edited", "", {"workouts": [{"items": items}]}, {})


def test_every_case_builds_a_valid_start_workout():
    for case in CASES:
        draft_from_json(build_workout(case))


def test_kept_corpus_and_section_checks():
    case = next(c for c in CASES if c["id"] == "X3")
    start = build_workout(case)["items"]
    added = {"id": "new-1", "move": "Bird-Dog", "type": "seconds", "value": 30, "section": "cooldown"}
    assert check_kept(run_for(case, start + [added]), ["s1", "s3"])[0]
    assert not check_kept(run_for(case, start[1:]), ["s1"])[0]
    assert check_added_section(run_for(case, start + [added]), "cooldown", 1)[0]
    assert not check_added_section(run_for(case, start), "cooldown", 1)[0]
    assert check_corpus_only(run_for(case, start + [added]))[0]
    assert not check_corpus_only(run_for(case, start + [{**added, "move": "Zottman Slam"}]))[0]


def test_minutes_check_counts_reps_at_four_seconds_and_rests():
    case = CASES[0]
    items = [{"id": "a", "move": "Bird-Dog", "type": "reps", "value": 15}, {"id": "b", "rest": 60}]
    assert check_minutes(run_for(case, items), 2.0, 2.0)[0]
