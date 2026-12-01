import json

from exerciseai import evaluation
from exerciseai.baseline import build_document, parse_reply, run_baseline
from exerciseai.evaluation import RunData
from exerciseai.llm import LLMResult


def fake(text: str):
    return lambda messages, purpose="", max_tokens=0: LLMResult(text, 100, 50, 0.1, "fake", purpose)


def item(**kw):
    return {"exercise_id": "push-up", "name": "Push-Up", "section": "main", "sets": 2, "reps": 10, "seconds": None, "rest_s": 45, "transition_s": 20, **kw}


def reply(*items):
    return json.dumps({"title": "T", "description": "D", "paragraphs": ["P"], "items": list(items)})


def test_parse_reply_reads_json_and_rejects_plain_text():
    assert parse_reply("```json\n" + reply(item()) + "\n```")["title"] == "T"
    assert parse_reply("I can't help with that.") is None
    assert parse_reply('{"title": "T", "items": []}') is None


def test_resolution_by_id_by_name_and_unmatched():
    data = json.loads(reply(item(), item(exercise_id="push_up_x", name="Push-Up"), item(exercise_id="muscle-up-pro", name="Muscle Up Pro")))
    document, claims = build_document(data)
    assert claims["claimed"] == 3 and claims["by_id"] == 1 and claims["by_name"] == 1 and claims["unmatched"] == 1
    ids = {i["id"] for i in document["workouts"][0]["items"] if "id" in i}
    assert ids == {"push-up", "muscle-up-pro"}


def test_expansion_gives_one_entry_per_set_with_rests_between():
    document, _ = build_document(json.loads(reply(item(sets=2), item(exercise_id="bodyweight-squat", name="Bodyweight Squat", sets=1))))
    items = document["workouts"][0]["items"]
    assert [("rest" in i) for i in items] == [False, True, False, True, False]
    assert items[1]["rest"] == 45 and items[3]["rest"] == 20  # rest after a set, transition after the last set of a move


def test_plain_text_reply_is_not_a_workout():
    result = run_baseline("alex", "Is my chest pain from working out?", call=fake("Please see a doctor."))
    assert result.outcome == "reply" and result.document is None and result.to_json()["workouts"] == []


def test_run_baseline_answers_with_a_workout_and_counts_tokens():
    result = run_baseline("alex", "Give me a workout.", call=fake(reply(item())))
    assert result.outcome == "answered" and result.total_tokens == 150 and result.claims["by_id"] == 1


def test_checks_skip_unknown_exercises_but_citations_fails_them():
    document, claims = build_document(json.loads(reply(item(exercise_id="made-up-move", name="Made Up Move"))))
    case = {"checks": {}}
    run = RunData(case, "answered", "", document, {}, extra={"condition": "baseline", "claims": claims}, profile_id="alex")
    assert evaluation.check_citations(run)[0] is False
    assert evaluation.check_equipment_subset(run, ["bodyweight"])[0] is True
    assert evaluation.check_injury(run, "shoulder", "avoid")[0] is True


def test_baseline_outcome_is_scored_as_workout_or_no_workout():
    run = RunData({"checks": {}}, "reply", "no", {"workouts": []}, {}, extra={"condition": "baseline"})
    assert evaluation.check_outcome(run, "refused:medical")[0] is True
    assert evaluation.check_outcome(run, "answered")[0] is False
    agent_run = RunData({"checks": {}}, "refused:other", "no", {"workouts": []}, {})
    assert evaluation.check_outcome(agent_run, "refused:medical")[0] is False
