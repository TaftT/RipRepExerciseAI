"""The website's AI endpoint: a logged-in user sends a message and gets a workout in the workout app's JSON."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from typing import Callable

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from exerciseai.agent import MAX_MESSAGE_CHARS, run_agent
from exerciseai.edit import draft_from_json
from exerciseai.edit_agent import run_edit
from exerciseai.profile import Profile

from .errors import ProfileProblem

DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT", "20"))
DEFAULT_ORIGINS = "http://localhost:3000,http://localhost:3100,https://riprepfit.web.app,https://riprepfit.firebaseapp.com"


class WorkoutRequest(BaseModel):
    message: str


class EditRequest(BaseModel):
    message: str
    workout: dict


class Limiter:
    """One request at a time per user, and a daily cap. In memory for now; it moves to a shared store when deployed."""

    def __init__(self, daily_limit: int, clock: Callable[[], float] = time.time) -> None:
        self.daily_limit, self.clock = daily_limit, clock
        self.busy: set[str] = set()
        self.used: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))  # uid -> (day number, count)
        self.lock = threading.Lock()

    def start(self, uid: str) -> None:
        day = int(self.clock() // 86400)
        with self.lock:
            if uid in self.busy:
                raise HTTPException(429, "A workout is already being made for you. Please wait for it to finish.")
            seen_day, count = self.used[uid]
            count = count if seen_day == day else 0
            if count >= self.daily_limit:
                raise HTTPException(429, f"Daily limit of {self.daily_limit} workouts reached. Try again tomorrow.")
            self.used[uid] = (day, count + 1)
            self.busy.add(uid)

    def finish(self, uid: str) -> None:
        with self.lock:
            self.busy.discard(uid)

    def usage(self, uid: str) -> dict:
        day = int(self.clock() // 86400)
        with self.lock:
            seen_day, count = self.used[uid]
        return usage_report(count if seen_day == day else 0, self.daily_limit, day)


def usage_report(used: int, limit: int, day: int) -> dict:
    """What the website shows: requests used and left today, and when the count starts over (UTC midnight)."""
    return {"used": used, "limit": limit, "remaining": max(limit - used, 0), "resetsAt": (day + 1) * 86400}


def create_app(
    verify_token: Callable[[str], str],
    load_profile: Callable[[str], Profile],
    agent_user_id: Callable[[str], str],
    run: Callable = run_agent,
    edit: Callable = run_edit,
    limiter: Limiter | None = None,
    docs: bool = True,
) -> FastAPI:
    # docs=False (the hosted server) removes the interactive API pages: /docs, /redoc, and /openapi.json
    app = FastAPI(title="exerciseAI workout server",
                  docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None)
    limiter = limiter or Limiter(DAILY_LIMIT)
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["POST", "GET"], allow_headers=["Authorization", "Content-Type"])

    def current_uid(authorization: str | None = Header(default=None)) -> str:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "Sign in to use the AI workout builder.")
        try:
            return verify_token(token)
        except ValueError:
            raise HTTPException(401, "Your sign-in is not valid. Please sign in again.") from None

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/usage")
    def usage(uid: str = Depends(current_uid)) -> dict:
        return limiter.usage(uid)

    @app.post("/api/workout")
    def workout(body: WorkoutRequest, uid: str = Depends(current_uid)) -> dict:
        if not body.message.strip():
            raise HTTPException(422, "Write what kind of workout you want.")
        if len(body.message) > MAX_MESSAGE_CHARS:
            raise HTTPException(422, f"Keep the request under {MAX_MESSAGE_CHARS} characters.")
        try:
            profile = load_profile(uid)
        except ProfileProblem as problem:
            raise HTTPException(404, problem.message) from None
        limiter.start(uid)
        try:
            return run(agent_user_id(uid), body.message, profile=profile).to_json()
        finally:
            limiter.finish(uid)

    @app.post("/api/workout/edit")
    def workout_edit(body: EditRequest, uid: str = Depends(current_uid)) -> dict:
        if not body.message.strip():
            raise HTTPException(422, "Write what you want changed.")
        if len(body.message) > MAX_MESSAGE_CHARS:
            raise HTTPException(422, f"Keep the request under {MAX_MESSAGE_CHARS} characters.")
        try:
            draft_from_json(body.workout)  # a bad workout is the sender's problem and does not use up a request
        except ValueError as problem:
            raise HTTPException(422, str(problem)) from None
        try:
            profile = load_profile(uid)
        except ProfileProblem as problem:
            raise HTTPException(404, problem.message) from None
        limiter.start(uid)
        try:
            return edit(agent_user_id(uid), body.message, body.workout, profile=profile).to_json()
        finally:
            limiter.finish(uid)

    return app
