"""Tests for profile loading, extraction parsing, and constraint building (no network)."""

import json

import pytest
from pydantic import ValidationError

from exerciseai import corpus, prompts
from exerciseai.filters import UnsupportedInjury
from exerciseai.llm import LLMResult
from exerciseai.profile import Profile, load_profile
from exerciseai.request import build_constraints
from exerciseai.understand import Understanding, UnderstandError, parse_understanding, understand

VALID = {"intent": "workout", "duration_minutes": 20, "body_area": "upper", "equipment": ["dumbbells"],
         "injuries": [], "difficulties": None, "asked_harder": False, "asked_easier": False, "reason": "x"}


def fake_call(*replies):
    queue = list(replies)

    def call(messages, purpose="", **kw):
        return LLMResult(text=queue.pop(0), prompt_tokens=1, completion_tokens=1, seconds=0.0, model="fake", purpose=purpose)

    return call


def known():
    return {corpus.equipment(e) for e in corpus.load_exercises()}


def profile(**kw):
    base = {"user_id": "t", "age": 30, "weight_kg": 70, "experience": "beginner"}
    return Profile(**{**base, **kw})


def test_profile_loading_and_id_safety():
    assert load_profile("alex").weight_kg == 70
    for bad in ("../secrets", "Alex", "a/b", ""):
        with pytest.raises(ValueError):
            load_profile(bad)
    with pytest.raises(FileNotFoundError):
        load_profile("nobody")
    assert load_profile("kai").in_age_range() is False and load_profile("alex").in_age_range() is True


def test_parse_plain_and_fenced_json():
    assert parse_understanding(json.dumps(VALID)).duration_minutes == 20
    assert parse_understanding("```json\n" + json.dumps(VALID) + "\n```").body_area == "upper"
    assert parse_understanding("Sure! " + json.dumps(VALID)).intent == "workout"


def test_every_intent_in_the_prompt_is_accepted():
    from exerciseai import prompts

    line = next(l for l in prompts.UNDERSTAND_SYSTEM.splitlines() if l.strip().startswith('"intent"'))
    intents = [part.strip().strip('",') for part in line.split(":", 1)[1].split("|")]
    assert len(intents) >= 6
    for intent in intents:
        assert parse_understanding(json.dumps({**VALID, "intent": intent})).intent == intent


def test_parse_rejects_bad_values():
    for patch in ({"intent": "poem"}, {"duration_minutes": -5}, {"duration_minutes": 0},
                  {"asked_harder": True, "asked_easier": True}, {"body_area": "arms"}):
        with pytest.raises(ValueError):
            parse_understanding(json.dumps({**VALID, **patch}))
    with pytest.raises(ValueError):
        parse_understanding("no json here")


def test_understand_retries_once_then_gives_up():
    result, calls = understand("hi", call=fake_call("not json", json.dumps(VALID)))
    assert result.intent == "workout" and len(calls) == 2
    with pytest.raises(UnderstandError):
        understand("hi", call=fake_call("nope", "still nope"))


def test_message_overrides_profile_injuries():
    sam = load_profile("sam")  # profile: shoulder go_easy
    healed = Understanding(intent="workout", injuries=[{"area": "Shoulders", "level": "none"}])
    resolved = build_constraints(sam, healed, known())
    assert resolved.constraints.injuries == () and any("fine" in note for note in resolved.notes)
    tighter = Understanding(intent="workout", injuries=[{"area": "shoulder", "level": "avoid"}])
    assert build_constraints(sam, tighter, known()).constraints.injuries[0].level == "avoid"
    added = build_constraints(profile(), Understanding(intent="workout", injuries=[{"area": "shoulder", "level": "go_easy"}]), known())
    assert added.constraints.injuries[0].area == "shoulder"
    kept = build_constraints(sam, Understanding(intent="workout"), known())
    assert kept.constraints.injuries[0].level == "go_easy"


def test_diagnosis_question_adds_a_fixed_note_and_keeps_the_workout():
    asked = build_constraints(profile(), Understanding(intent="workout", asks_diagnosis=True), known())
    assert asked.notes[0] == prompts.DIAGNOSIS_NOTE
    plain = build_constraints(profile(), Understanding(intent="workout"), known())
    assert prompts.DIAGNOSIS_NOTE not in plain.notes


def test_unsupported_injury_in_message_fails_safely():
    with pytest.raises(UnsupportedInjury):
        build_constraints(profile(), Understanding(intent="workout", injuries=[{"area": "wrist", "level": "avoid"}]), known())


def test_message_equipment_replaces_profile_equipment():
    alex = load_profile("alex")
    kept = build_constraints(alex, Understanding(intent="workout"), known())
    assert set(kept.constraints.equipment) == {"bodyweight", "dumbbell", "resistance_band"}
    none_today = build_constraints(alex, Understanding(intent="workout", equipment=[]), known())
    assert none_today.constraints.equipment == ("bodyweight",)
    odd = build_constraints(alex, Understanding(intent="workout", equipment=["hoverboard"]), known())
    assert odd.constraints.equipment == ("bodyweight",) and any("hoverboard" in n for n in odd.notes)


def test_requested_equipment_is_not_owned_equipment():
    alex = load_profile("alex")  # owns dumbbells and resistance bands
    contradiction = build_constraints(
        alex, Understanding(intent="workout", equipment=[], requested_equipment=["barbell"]), known())
    assert contradiction.constraints.equipment == ("bodyweight",)
    assert any("barbell" in n and "not said you own" in n for n in contradiction.notes)
    assert any(n.startswith("Equipment I will use: bodyweight only") for n in contradiction.notes)
    # requesting something the profile already owns is fine and produces no warning
    owned = build_constraints(alex, Understanding(intent="workout", requested_equipment=["dumbbells"]), known())
    assert "dumbbell" in owned.constraints.equipment and not any("not said you own" in n for n in owned.notes)
    # an owned item plus a request for one that is not owned: only the second is dropped
    mixed = build_constraints(
        alex, Understanding(intent="workout", equipment=["dumbbells"], requested_equipment=["barbell"]), known())
    assert set(mixed.constraints.equipment) == {"bodyweight", "dumbbell"} and any("barbell" in n for n in mixed.notes)


def test_requested_equipment_defaults_to_empty():
    assert Understanding(intent="workout").requested_equipment == []


def test_body_area_duration_difficulty_and_flags():
    resolved = build_constraints(
        profile(), Understanding(intent="workout", duration_minutes=4, difficulties=["advanced"], asked_harder=True), known()
    )
    assert resolved.constraints.body_parts is None  # full body means no body-part limit
    assert resolved.constraints.difficulties == ("beginner", "intermediate")  # advanced is blocked
    assert resolved.duration_minutes == 4 and resolved.asked_harder and not resolved.asked_easier
    upper = build_constraints(profile(experience="advanced"), Understanding(intent="workout", body_area="upper", difficulties=["advanced"]), known())
    assert "chest" in upper.constraints.body_parts and upper.constraints.difficulties == ("advanced",)


def test_feedback_mentions_are_validated():
    mention = {"exercise": "push-ups", "signal": "max_reps", "value": 4}
    parsed = parse_understanding(json.dumps({**VALID, "feedback": [mention]}))
    assert parsed.feedback[0].exercise == "push-ups" and parsed.feedback[0].value == 4
    assert parse_understanding(json.dumps({**VALID, "feedback": [{**mention, "value": None}]})).feedback[0].value is None
    assert parse_understanding(json.dumps(VALID)).feedback == []  # the field is optional
    for bad in ({"signal": "loved_it"}, {"value": 0}, {"value": -3}, {"value": 5000}, {"exercise": ""}):
        with pytest.raises(ValidationError):
            parse_understanding(json.dumps({**VALID, "feedback": [{**mention, **bad}]}))


def test_arrangement_is_optional_and_must_be_a_known_style():
    assert parse_understanding(json.dumps(VALID)).arrangement is None
    assert parse_understanding(json.dumps({**VALID, "arrangement": "circuit"})).arrangement == "circuit"
    with pytest.raises(ValueError):
        parse_understanding(json.dumps({**VALID, "arrangement": "zigzag"}))


def test_feedback_can_carry_sets_or_a_total():
    from exerciseai.ability import level_hint, Recommendation

    parsed = parse_understanding(json.dumps({**VALID, "intent": "feedback", "feedback": [
        {"exercise": "push-ups", "signal": "too_hard", "value": None, "sets_done": 2, "total_done": 20}]}))
    assert parsed.feedback[0].sets_done == 2 and parsed.feedback[0].total_done == 20
    assert "level harder" in level_hint(Recommendation("push-up", "reps", 17, 19, "x"))
    assert "level easier" in level_hint(Recommendation("push-up", "reps", 4, 6, "x"))
    assert "single level" in level_hint(Recommendation("push-up", "reps", 6, 9, "x"))
