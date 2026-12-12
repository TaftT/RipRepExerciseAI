import pytest
from fastapi import HTTPException

from exerciseai.ability import Record
from exerciseai.feedback import MAX_RECORDS, PlanEntry
from server.firestore_state import BUSY_SECONDS, FirestoreFeedbackStore, FirestoreLimiter, next_usage

DAY = 86400


class FakeSnapshot:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class FakeRef:
    def __init__(self, store, key):
        self.store, self.key = store, key

    def get(self, **kwargs):
        return FakeSnapshot(self.store.get(self.key))

    def set(self, data, merge=False):
        self.store[self.key] = {**self.store.get(self.key, {}), **data} if merge else dict(data)


class FakeDb:
    def __init__(self):
        self.docs = {}

    def collection(self, name):
        db = self

        class Collection:
            def document(self, doc_id):
                return FakeRef(db.docs, (name, doc_id))

        return Collection()


def test_first_request_starts_and_marks_busy():
    state = next_usage(None, 10 * DAY + 5, 20)
    assert state == {"day": 10, "count": 1, "busy_until": 10 * DAY + 5 + BUSY_SECONDS}


def test_a_second_request_while_busy_is_refused():
    state = next_usage(None, 100, 20)
    with pytest.raises(HTTPException) as error:
        next_usage(state, 101, 20)
    assert error.value.status_code == 429 and "already being made" in error.value.detail


def test_a_busy_mark_expires_so_a_crashed_instance_cannot_lock_a_user_out():
    state = next_usage(None, 100, 20)
    assert next_usage(state, 100 + BUSY_SECONDS + 1, 20)["count"] == 2


def test_the_daily_cap_holds_and_resets_the_next_day():
    state = {"day": 5, "count": 20, "busy_until": 0}
    with pytest.raises(HTTPException) as error:
        next_usage(state, 5 * DAY + 100, 20)
    assert error.value.status_code == 429 and "Daily limit of 20" in error.value.detail
    assert next_usage(state, 6 * DAY + 1, 20)["count"] == 1


def test_finish_clears_busy_but_keeps_the_count():
    db = FakeDb()
    db.docs[("aiUsage", "uid1")] = {"day": 1, "count": 3, "busy_until": 9999999999}
    FirestoreLimiter(db, 20).finish("uid1")
    assert db.docs[("aiUsage", "uid1")] == {"day": 1, "count": 3, "busy_until": 0}


def test_feedback_store_keeps_reports_and_the_last_plan():
    store = FirestoreFeedbackStore(FakeDb())
    assert store.history("u-abc") == [] and store.last_plan("u-abc") == []
    store.add("u-abc", [Record("push-up", "max_reps", 4.0)])
    store.add("u-abc", [Record("plank", "max_seconds", 30.0)])
    store.save_plan("u-abc", [PlanEntry("push-up", 2, reps=5), PlanEntry("plank", 2, seconds=30)])
    history = store.history("u-abc")
    assert [(r.exercise_id, r.signal, r.value) for r in history] == [("push-up", "max_reps", 4.0), ("plank", "max_seconds", 30.0)]
    assert all(r.at for r in history)
    assert store.last_plan("u-abc") == [PlanEntry("push-up", 2, reps=5), PlanEntry("plank", 2, seconds=30)]
    store.add("u-abc", [Record("squat", "max_reps", 9.0)])
    assert len(store.last_plan("u-abc")) == 2  # saving reports does not erase the plan


def test_feedback_store_keeps_only_the_newest_reports():
    store = FirestoreFeedbackStore(FakeDb())
    store.add("u-abc", [Record("push-up", "max_reps", float(i)) for i in range(MAX_RECORDS + 5)])
    history = store.history("u-abc")
    assert len(history) == MAX_RECORDS and history[-1].value == MAX_RECORDS + 4


def test_feedback_store_ignores_damaged_data_and_bad_ids():
    db = FakeDb()
    db.docs[("aiAgentState", "u-abc")] = {"records": "nonsense", "plan": [{"exercise_id": 3}]}
    store = FirestoreFeedbackStore(db)
    assert store.history("u-abc") == [] and store.last_plan("u-abc") == []
    with pytest.raises(ValueError):
        store.history("../etc")


def test_usage_of_reads_today_only():
    from server.firestore_state import usage_of

    assert usage_of(None, 5 * DAY + 1, 20) == {"used": 0, "limit": 20, "remaining": 20, "resetsAt": 6 * DAY}
    assert usage_of({"day": 5, "count": 7}, 5 * DAY + 1, 20)["remaining"] == 13
    assert usage_of({"day": 4, "count": 7}, 5 * DAY + 1, 20)["used"] == 0
