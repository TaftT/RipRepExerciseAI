import threading
import time

import pytest
from fastapi.testclient import TestClient

from exerciseai.profile import Profile
from server.app import Limiter, create_app
from server.errors import ProfileProblem
from server.firebase import agent_user_id

GOOD = {"Authorization": "Bearer good"}


class FakeResult:
    def to_json(self):
        return {"workouts": [], "meta": {"outcome": "answered"}}


def make(profile="ok", run=None, limiter=None, edit=None):
    calls = []

    def verify(token):
        if token != "good":
            raise ValueError("bad")
        return "UidABC123"

    def fake_run(user_id, message, *, profile):
        calls.append((user_id, message, profile))
        return FakeResult()

    def load(uid):
        if profile != "ok":
            raise ProfileProblem(profile)
        return Profile(user_id="x", age=30, weight_kg=70)

    def fake_edit(user_id, message, workout, *, profile):
        calls.append((user_id, message, workout))
        return FakeResult()

    app = create_app(verify, load, agent_user_id, run or fake_run, edit or fake_edit, limiter)
    return TestClient(app), calls


def test_health_needs_no_login():
    client, _ = make()
    assert client.get("/api/health").json() == {"ok": True}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "good"}, {"Authorization": "Bearer "}])
def test_workout_requires_a_valid_token(headers):
    client, calls = make()
    assert client.post("/api/workout", json={"message": "hi"}, headers=headers).status_code == 401
    assert calls == []


def test_workout_runs_the_agent_with_a_hashed_user_id_and_the_profile():
    client, calls = make()
    response = client.post("/api/workout", json={"message": "20 min, no equipment"}, headers=GOOD)
    assert response.status_code == 200 and response.json()["meta"]["outcome"] == "answered"
    user_id, message, profile = calls[0]
    assert user_id == agent_user_id("UidABC123") and "UidABC123" not in user_id and message == "20 min, no equipment"
    assert profile.age == 30


def test_agent_user_id_is_stable_distinct_and_valid():
    import re

    assert agent_user_id("a") == agent_user_id("a") != agent_user_id("A")
    assert re.fullmatch(r"[a-z0-9_-]{1,40}", agent_user_id("AbC123XyZ"))


@pytest.mark.parametrize("why", ["Fill in your fitness profile first.", "Confirm your birth date on the Account page first."])
def test_profile_problems_are_404_with_their_own_message(why):
    client, calls = make(profile=why)
    response = client.post("/api/workout", json={"message": "hi"}, headers=GOOD)
    assert response.status_code == 404 and response.json()["detail"] == why and calls == []


def test_age_is_whole_years_and_counts_the_birthday_itself():
    from datetime import date

    from server.firebase import age_on

    assert age_on(2000, 6, 15, date(2026, 6, 14)) == 25
    assert age_on(2000, 6, 15, date(2026, 6, 15)) == 26
    assert age_on(2000, 12, 31, date(2026, 1, 1)) == 25
    assert age_on(2004, 2, 29, date(2026, 2, 28)) == 21


@pytest.mark.parametrize("message", ["", "   ", "x" * 1001])
def test_bad_messages_are_rejected_before_the_agent(message):
    client, calls = make()
    assert client.post("/api/workout", json={"message": message}, headers=GOOD).status_code == 422 and calls == []


def test_daily_limit_then_a_new_day():
    now = [1_000_000.0]
    client, calls = make(limiter=Limiter(2, clock=lambda: now[0]))
    codes = [client.post("/api/workout", json={"message": "hi"}, headers=GOOD).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and len(calls) == 2
    now[0] += 86400
    assert client.post("/api/workout", json={"message": "hi"}, headers=GOOD).status_code == 200


def test_one_request_at_a_time_per_user():
    limiter = Limiter(20)
    limiter.start("u1")
    with pytest.raises(Exception) as busy:
        limiter.start("u1")
    assert busy.value.status_code == 429
    limiter.start("u2")
    limiter.finish("u1")
    limiter.start("u1")


def test_a_failed_run_releases_the_user():
    limiter = Limiter(20)

    def boom(*args, **kwargs):
        raise RuntimeError("model down")

    client, _ = make(run=boom, limiter=limiter)
    response = client.post("/api/workout", json={"message": "hi"}, headers=GOOD)
    assert response.status_code == 500 and "model down" not in response.text  # the cause stays in the log
    assert limiter.busy == set()


def test_cors_allows_only_listed_origins():
    client, _ = make()
    ok = client.options("/api/workout", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    bad = client.options("/api/workout", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


def test_goal_ids_become_words():
    from server.firebase import goal_words

    assert goal_words(["lose_weight", "strength", "general_fitness"]) == ["lose weight", "strength", "general fitness"]
    assert goal_words([]) == []


def test_api_pages_are_on_by_default_and_can_be_turned_off():
    def check(**kw):
        app = create_app(lambda t: "u", lambda u: None, agent_user_id, **kw)
        client = TestClient(app)
        return [client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")], client.get("/api/health").status_code

    assert check() == ([200, 200, 200], 200)
    assert check(docs=False) == ([404, 404, 404], 200)


WORKOUT = {"title": "Day", "items": [{"id": "a", "type": "reps", "move": "Squat", "value": 10}]}


def test_edit_runs_with_the_workout_and_requires_login():
    client, calls = make()
    body = {"message": "shorter", "workout": WORKOUT}
    assert client.post("/api/workout/edit", json=body).status_code == 401
    response = client.post("/api/workout/edit", json=body, headers=GOOD)
    assert response.status_code == 200 and response.json()["meta"]["outcome"] == "answered"
    user_id, message, workout = calls[0]
    assert user_id == agent_user_id("UidABC123") and message == "shorter" and workout == WORKOUT


@pytest.mark.parametrize("body", [
    {"message": " ", "workout": WORKOUT},
    {"message": "x" * 5000, "workout": WORKOUT},
    {"message": "shorter", "workout": {"title": "Day", "items": []}},
    {"message": "shorter", "workout": {"title": "Day", "items": [{"id": "a"}]}},
])
def test_bad_edit_requests_are_422_and_use_no_request(body):
    limiter = Limiter(1)
    client, calls = make(limiter=limiter)
    assert client.post("/api/workout/edit", json=body, headers=GOOD).status_code == 422
    assert calls == [] and limiter.used == {}


def test_edit_shares_the_daily_limit_and_profile_errors():
    client, calls = make(limiter=Limiter(1))
    ok = {"message": "shorter", "workout": WORKOUT}
    assert client.post("/api/workout/edit", json=ok, headers=GOOD).status_code == 200
    assert client.post("/api/workout", json={"message": "hi"}, headers=GOOD).status_code == 429
    client, _ = make(profile="Fill in your profile first.")
    assert client.post("/api/workout/edit", json=ok, headers=GOOD).status_code == 404


def test_usage_counts_down_and_resets_at_utc_midnight():
    now = [3 * 86400 + 100]
    client, _ = make(limiter=Limiter(3, clock=lambda: now[0]))
    assert client.get("/api/usage").status_code == 401
    assert client.get("/api/usage", headers=GOOD).json() == {"used": 0, "limit": 3, "remaining": 3, "resetsAt": 4 * 86400}
    client.post("/api/workout", json={"message": "a"}, headers=GOOD)
    client.post("/api/workout/edit", json={"message": "b", "workout": {"title": "t", "items": [{"id": "a", "move": "x", "type": "reps", "value": 5}]}}, headers=GOOD)
    assert client.get("/api/usage", headers=GOOD).json()["remaining"] == 1
    now[0] += 86400
    assert client.get("/api/usage", headers=GOOD).json()["remaining"] == 3


def test_a_job_is_started_then_polled_to_its_result():
    client, calls = make()
    start = client.post("/api/jobs", json={"kind": "create", "message": "hi"}, headers=GOOD)
    assert start.status_code == 202 and set(start.json()) >= {"id", "status", "position"}
    job_id = start.json()["id"]
    for _ in range(100):
        polled = client.get(f"/api/jobs/{job_id}", headers=GOOD).json()
        if polled["status"] == "done":
            break
        time.sleep(0.05)
    assert polled["status"] == "done" and polled["result"]["meta"]["outcome"] == "answered" and len(calls) == 1
    assert client.get("/api/jobs/nope", headers=GOOD).status_code == 404
    assert client.get(f"/api/jobs/{job_id}").status_code == 401


@pytest.mark.parametrize("body", [
    {"kind": "edit", "message": "shorter"},
    {"kind": "create", "message": "hi", "workout": WORKOUT},
    {"kind": "other", "message": "hi"},
    {"kind": "create", "message": " "},
])
def test_bad_job_requests_are_422_and_use_no_request(body):
    limiter = Limiter(1)
    client, calls = make(limiter=limiter)
    assert client.post("/api/jobs", json=body, headers=GOOD).status_code == 422
    assert calls == [] and limiter.used == {}


def test_a_job_can_be_cancelled_and_the_daily_limit_stops_a_new_one():
    gate = threading.Event()

    def slow(user_id, message, *, profile):
        gate.wait(5)
        return FakeResult()

    client, _ = make(run=slow, limiter=Limiter(1))
    job_id = client.post("/api/jobs", json={"kind": "create", "message": "hi"}, headers=GOOD).json()["id"]
    assert client.post("/api/jobs", json={"kind": "create", "message": "again"}, headers=GOOD).status_code == 429
    assert client.delete(f"/api/jobs/{job_id}", headers=GOOD).status_code == 200
    gate.set()
