"""The website's AI endpoint: a logged-in user sends a message and gets a workout in the workout app's JSON."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from typing import Callable, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from exerciseai.agent import MAX_MESSAGE_CHARS, run_agent
from exerciseai.edit import draft_from_json
from exerciseai.edit_agent import run_edit
from exerciseai.profile import Profile

from .errors import ProfileProblem
from .job_queue import Job, JobQueue

DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT", "5"))
MAX_RUNNING = int(os.getenv("AI_MAX_RUNNING", "1"))  # model runs at the same time
MAX_WAITING = int(os.getenv("AI_MAX_WAITING", "5"))  # people waiting behind them
WAIT_SECONDS = 290  # the older routes wait this long for a result (Cloud Run stops a request at 300)
DEFAULT_ORIGINS = "http://localhost:3000,http://localhost:3100,https://riprepfit.web.app,https://riprepfit.firebaseapp.com"


class WorkoutRequest(BaseModel):
    message: str


class EditRequest(BaseModel):
    message: str
    workout: dict


class JobRequest(BaseModel):
    kind: Literal["create", "edit"]
    message: str
    workout: dict | None = None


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
    queue: JobQueue | None = None,
) -> FastAPI:
    # docs=False (the hosted server) removes the interactive API pages: /docs, /redoc, and /openapi.json
    app = FastAPI(title="exerciseAI workout server",
                  docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None)
    limiter = limiter or Limiter(DAILY_LIMIT)
    queue = queue or JobQueue(limiter, MAX_RUNNING, MAX_WAITING)
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["POST", "GET", "DELETE"], allow_headers=["Authorization", "Content-Type"])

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

    def prepare(uid: str, message: str, workout: dict | None = None) -> Callable[[], dict]:
        """Checks a request and loads the profile; what comes back is the work to do when its turn comes."""
        editing = workout is not None
        if not message.strip():
            raise HTTPException(422, "Write what you want changed." if editing else "Write what kind of workout you want.")
        if len(message) > MAX_MESSAGE_CHARS:
            raise HTTPException(422, f"Keep the request under {MAX_MESSAGE_CHARS} characters.")
        if editing:
            try:
                draft_from_json(workout)  # a bad workout is the sender's problem and does not use up a request
            except ValueError as problem:
                raise HTTPException(422, str(problem)) from None
        try:
            profile = load_profile(uid)
        except ProfileProblem as problem:
            raise HTTPException(404, problem.message) from None
        agent_id = agent_user_id(uid)
        if editing:
            return lambda: edit(agent_id, message, workout, profile=profile).to_json()
        return lambda: run(agent_id, message, profile=profile).to_json()

    def wait_for(job: Job) -> dict:
        """What the older routes do: stand in line and answer when the work is done."""
        if not job.done.wait(WAIT_SECONDS):
            queue.cancel(job.id, job.uid)
            raise HTTPException(504, "The AI took too long. Please try again.")
        if job.status == "failed" and job.error:
            raise HTTPException(*job.error)
        if job.result is None:
            raise HTTPException(500, "The AI builder had a problem. Please try again.")
        return job.result

    def view(job: Job) -> dict:
        reply: dict = {"id": job.id, "status": job.status, "position": queue.position(job)}
        if job.status == "done":
            reply["result"] = job.result
        if job.status == "failed" and job.error:
            reply["error"] = {"status": job.error[0], "message": job.error[1]}
        return reply

    @app.post("/api/workout")
    def workout(body: WorkoutRequest, uid: str = Depends(current_uid)) -> dict:
        return wait_for(queue.submit(uid, prepare(uid, body.message)))

    @app.post("/api/workout/edit")
    def workout_edit(body: EditRequest, uid: str = Depends(current_uid)) -> dict:
        return wait_for(queue.submit(uid, prepare(uid, body.message, body.workout)))

    @app.post("/api/jobs", status_code=202)
    def job_start(body: JobRequest, uid: str = Depends(current_uid)) -> dict:
        if (body.kind == "edit") != (body.workout is not None):
            raise HTTPException(422, "An edit needs the workout, and a new workout must not send one.")
        return view(queue.submit(uid, prepare(uid, body.message, body.workout)))

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str, uid: str = Depends(current_uid)) -> dict:
        job = queue.get(job_id, uid)
        if not job:
            raise HTTPException(404, "That request was not found. It may have finished long ago.")
        return view(job)

    @app.delete("/api/jobs/{job_id}")
    def job_cancel(job_id: str, uid: str = Depends(current_uid)) -> dict:
        job = queue.cancel(job_id, uid)
        if not job:
            raise HTTPException(404, "That request was not found. It may have finished long ago.")
        return view(job)

    return app
