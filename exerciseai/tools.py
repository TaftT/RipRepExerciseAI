"""The five tools the planner can call.

They are created per run, so the user's constraints, weight and requested duration live
inside them. The model cannot see or change those; it can only narrow a search.
Errors come back as JSON text so the model can recover instead of crashing the run.
"""

from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from . import corpus, diag, plan_check, prescription, store
from .prescription import Item
from .profile import Profile
from .workout_json import clean_text
from .request import Resolved

MAX_TOP_K = 15
MAX_QUERY_CHARS = 300


class PlanItem(BaseModel):
    exercise_id: str = Field(description="An id returned by search_exercises")
    section: Literal["warmup", "main", "cooldown"] = "main"
    level: Literal["easier", "default", "harder"] = Field(description="Difficulty level you chose for this exercise")
    sets: int
    reps: int | None = Field(default=None, description="Repetitions per set. Give reps or seconds, not both")
    seconds: int | None = Field(default=None, description="Seconds per set: a hold, or a timed set")
    tempo_s: float | None = Field(default=None, description="Seconds per repetition (3 to 5). Not for holds")
    rest_s: int = Field(default=60, description="Rest between sets in seconds")
    transition_s: int = Field(default=30, description="Pause after this exercise before the next, in seconds")
    reason: str = ""
    cue: str = Field(default="", description="Usually empty. Only a warning specific to this user (injury, ability, request) or a change from the usual way to do the move, at most 80 characters. Never repeat general tips; the app already shows them.")

    def to_item(self) -> Item:
        data = self.model_dump()
        data["cue"] = clean_text(data["cue"], 80)
        return Item(**data)


class SearchArgs(BaseModel):
    query: str = Field(description="What to look for, in plain words, e.g. 'bodyweight core stability'")
    top_k: int = Field(default=8, description="How many results, 1 to 15")
    body_part: str | None = Field(default=None, description="Optional: narrow to one body part, e.g. core, chest, upper_legs")


class DetailArgs(BaseModel):
    exercise_id: str


class PlanArgs(BaseModel):
    items: list[PlanItem] = Field(description="The draft workout, in order")


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))  # compact: tool results are resent every round


def make_tools(resolved: Resolved, profile: Profile) -> list[StructuredTool]:
    constraints = resolved.constraints
    seen: set[str] = set()  # ids already returned by earlier searches in this run

    def search_exercises(query: str, top_k: int = 8, body_part: str | None = None) -> str:
        top_k = max(1, min(int(top_k), MAX_TOP_K))
        where = constraints.where()
        if body_part:
            if constraints.body_parts is not None and body_part not in constraints.body_parts:
                return _json({"error": f"body_part must be one of {list(constraints.body_parts)} for this request"})
            extra = {"body_part": body_part}
            where = extra if where is None else {"$and": [where, extra]}
        try:
            rows = store.search(query[:MAX_QUERY_CHARS], top_k, where)
        except Exception as error:
            diag.failure("search", error)
            return _json({"error": f"search failed ({type(error).__name__}); try again or use fewer calls"})
        facts = prescription.facts()
        results = [
            {
                "id": row["id"],
                "name": row["metadata"]["name"],
                "body_part": row["metadata"]["body_part"],
                "equipment": row["metadata"]["equipment"],
                "difficulty": row["metadata"]["difficulty"],
                "static_hold": row["metadata"]["force_type"] == "static",
                "one_sided": bool(facts[row["id"]].get("is_unilateral")),
            }
            for row in rows
        ]
        if not results:
            return _json({"results": [], "note": "no allowed exercises match; change the query or body_part"})
        answer = {"results": results}
        fresh = [r for r in results if r["id"] not in seen]
        if len(fresh) * 2 < len(results):  # fewer than half are new: the planner is going in circles
            answer["note"] = (
                f"only {len(fresh)} of these {len(results)} exercises are new; the rest were already returned by earlier "
                "searches. This user's limits leave few exercises for this area, so stop searching and draft the plan "
                "from the exercises you have."
            )
        seen.update(r["id"] for r in results)
        return _json(answer)

    def get_exercise_details(exercise_id: str) -> str:
        exercise = prescription.facts().get(exercise_id)
        if exercise is None:
            return _json({"error": "unknown exercise id"})
        reasons = constraints.explain(corpus.metadata(exercise))
        if reasons:
            return _json({"error": f"not available for this user: it {reasons[0]}"})
        return _json(
            {
                "id": exercise_id,
                "name": exercise["name_en"],
                "description": exercise.get("description_en", ""),
                "instructions": corpus.as_list(exercise.get("instructions_en")),
                "tips": corpus.as_list(exercise.get("tips_en")),
                "primary_muscles": corpus.as_list(exercise.get("primary_muscles")),
                "secondary_muscles": corpus.as_list(exercise.get("secondary_muscles")),
                "equipment": corpus.equipment(exercise),
                "difficulty": exercise.get("difficulty"),
                "static_hold": exercise.get("force_type") == "static",
                "one_sided": bool(exercise.get("is_unilateral")),
                "met": exercise["met"],
            }
        )

    def _items(items: list[PlanItem]) -> list[Item]:
        return [item.to_item() for item in items]

    def estimate_duration(items: list[PlanItem]) -> str:
        plan = _items(items)
        unknown = [i.exercise_id for i in plan if i.exercise_id not in prescription.facts()]
        if unknown:
            return _json({"errors": [f"unknown exercise ids: {sorted(set(unknown))}"]})
        if not prescription.computable(plan):
            return _json({"errors": prescription.validate_plan(plan, resolved.asked_harder)})
        timing = prescription.estimate_duration(plan)
        answer = {
            "minutes": round(timing["minutes"], 2),
            "minutes_at_3s_per_rep": round(prescription.estimate_duration(plan, tempo_override=3)["minutes"], 2),
            "minutes_at_5s_per_rep": round(prescription.estimate_duration(plan, tempo_override=5)["minutes"], 2),
            "work_s": timing["work_s"],
            "rest_s": timing["rest_s"],
            "transition_s": timing["transition_s"],
            "requested_minutes": resolved.duration_minutes,
            "errors": prescription.validate_plan(plan, resolved.asked_harder),
        }
        if resolved.duration_minutes:
            helped = plan_check.duration_help(plan, resolved.duration_minutes, resolved.asked_harder)
            if helped:
                answer["duration_help"] = helped
        return _json(answer)

    def calculate_calories(items: list[PlanItem]) -> str:
        plan = _items(items)
        unknown = [i.exercise_id for i in plan if i.exercise_id not in prescription.facts()]
        if unknown:
            return _json({"errors": [f"unknown exercise ids: {sorted(set(unknown))}"]})
        if not prescription.computable(plan):
            return _json({"errors": prescription.validate_plan(plan, resolved.asked_harder)})
        per_item = [
            {"id": i.exercise_id, "kcal": round(prescription.item_calories(i, profile.weight_kg), 1)} for i in plan
        ]
        return _json(
            {
                "total_kcal": round(sum(p["kcal"] for p in per_item), 1),
                "per_exercise": per_item,
                "note": "estimate from MET and active time only; rest is not counted",
            }
        )

    def check_plan(items: list[PlanItem]) -> str:
        result = plan_check.check_plan(
            _items(items), constraints, resolved.duration_minutes, resolved.body_area, resolved.asked_harder,
            resolved.recommendations,
        )
        answer = {
            "ok": result.ok,
            "errors": result.errors,
            "warnings": result.warnings,
            "minutes": result.minutes,
            "minutes_at_3s_per_rep": result.minutes_at_3s,
            "minutes_at_5s_per_rep": result.minutes_at_5s,
            "requested_minutes": resolved.duration_minutes,
        }
        if result.duration_help:
            answer["duration_help"] = result.duration_help
        if result.ok:
            answer["next"] = "This plan passed every check. Reply now with exactly this plan as your final answer; do not change it or call more tools."
        return _json(answer)

    return [
        StructuredTool.from_function(
            search_exercises,
            name="search_exercises",
            args_schema=SearchArgs,
            description="Search the exercise database by meaning. Only returns exercises this user is allowed to do. "
            "Call it several times with different queries or body parts to build a varied workout.",
        ),
        StructuredTool.from_function(
            get_exercise_details,
            name="get_exercise_details",
            args_schema=DetailArgs,
            description="Get the full description, instructions, tips and muscles for one exercise id from search results.",
        ),
        StructuredTool.from_function(
            estimate_duration,
            name="estimate_duration",
            args_schema=PlanArgs,
            description="Compute the total time of a draft workout, including rests, and the time at 3 and 5 seconds per rep.",
        ),
        StructuredTool.from_function(
            calculate_calories,
            name="calculate_calories",
            args_schema=PlanArgs,
            description="Estimate calories burned by a draft workout for this user.",
        ),
        StructuredTool.from_function(
            check_plan,
            name="check_plan",
            args_schema=PlanArgs,
            description="Run every rule on a draft workout and list exact errors. Call this before giving a final answer.",
        ),
    ]
