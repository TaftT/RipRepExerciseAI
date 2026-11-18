"""Feedback stores: the interface the agent uses, the JSON file version, and its failure modes."""

import json

import pytest

from exerciseai.ability import Record
from exerciseai.feedback import MAX_RECORDS, JsonFileFeedbackStore, MemoryFeedbackStore


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path):
    return MemoryFeedbackStore() if request.param == "memory" else JsonFileFeedbackStore(tmp_path / "state")


def test_history_starts_empty_and_add_stamps_and_keeps_order(store):
    assert store.history("alex") == []
    store.add("alex", [Record("push-up", "max_reps", 4)])
    store.add("alex", [Record("push-up", "too_easy", 6), Record("plank", "max_seconds", 20, "2020-01-01")])
    history = store.history("alex")
    assert [(r.exercise_id, r.signal, r.value) for r in history] == [
        ("push-up", "max_reps", 4), ("push-up", "too_easy", 6), ("plank", "max_seconds", 20)]
    assert history[0].at and history[1].at and history[0].at <= history[1].at  # stamped, in order (the clock may tie)
    assert history[2].at == "2020-01-01"  # a given timestamp is kept


def test_users_are_separate_and_ids_are_validated(store):
    store.add("alex", [Record("push-up", "max_reps", 4)])
    assert store.history("sam") == []
    for bad in ("../alex", "Alex", "", "a b", "x" * 41):
        with pytest.raises(ValueError):
            store.history(bad)
        with pytest.raises(ValueError):
            store.add(bad, [Record("push-up", "max_reps", 4)])


def test_only_the_newest_records_are_kept(store):
    store.add("alex", [Record("push-up", "max_reps", i + 1, f"{i:05d}") for i in range(MAX_RECORDS + 5)])
    history = store.history("alex")
    assert len(history) == MAX_RECORDS and history[0].value == 6 and history[-1].value == MAX_RECORDS + 5


def test_the_file_store_survives_a_damaged_or_odd_file(tmp_path):
    store = JsonFileFeedbackStore(tmp_path)
    (tmp_path / "alex.json").write_text("{not json", encoding="utf-8")
    assert store.history("alex") == []
    (tmp_path / "alex.json").write_text(json.dumps([
        {"exercise_id": "push-up", "signal": "max_reps", "value": 4, "at": "1"},
        {"exercise_id": "push-up", "signal": "bogus", "value": 4},   # unknown signal: skipped
        {"signal": "max_reps", "value": 4},                          # no exercise: skipped
        "not a record", {"exercise_id": "plank", "signal": "too_easy", "value": "x"},  # a non-number value becomes None
    ]), encoding="utf-8")
    assert [(r.exercise_id, r.signal, r.value) for r in store.history("alex")] == [
        ("push-up", "max_reps", 4.0), ("plank", "too_easy", None)]
    store.add("alex", [Record("push-up", "too_hard", 10)])  # adding repairs the file
    assert len(store.history("alex")) == 3


def test_the_file_store_leaves_no_temp_files_and_persists_across_instances(tmp_path):
    JsonFileFeedbackStore(tmp_path).add("alex", [Record("push-up", "max_reps", 4)])
    assert [p.name for p in tmp_path.iterdir()] == ["alex.json"]
    assert JsonFileFeedbackStore(tmp_path).history("alex")[0].value == 4


def test_last_plan_round_trips_and_is_replaced_not_appended(store):
    from exerciseai.feedback import PlanEntry

    assert store.last_plan("alex") == []
    store.save_plan("alex", [PlanEntry("push-up", 3, reps=10), PlanEntry("plank", 2, seconds=30)])
    store.save_plan("alex", [PlanEntry("push-up", 2, reps=12)])
    assert store.last_plan("alex") == [PlanEntry("push-up", 2, reps=12)]
    assert store.history("alex") == []  # the plan is not a report
