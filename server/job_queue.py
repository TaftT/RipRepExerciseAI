"""A first-in-first-out queue for AI requests: a few run at once, the rest wait their turn.

Lives in the memory of one server instance, so the hosted server is limited to one instance. A request counts toward
the daily limit only when it starts running; leaving the line while waiting costs nothing.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from fastapi import HTTPException

log = logging.getLogger("exerciseai.queue")

KEEP_SECONDS = 600  # a finished job can be read for this long
BUSY = "The AI is busy right now. Please try again in a few minutes."
ACTIVE = "You already have a request in line. Wait for it to finish, or cancel it."
FAILED = "The AI builder had a problem. Please try again."


@dataclass
class Job:
    id: str
    uid: str
    run: Callable[[], dict]
    status: str = "waiting"  # waiting, running, done, failed or cancelled
    result: dict | None = None
    error: tuple[int, str] | None = None  # HTTP status and the text to show
    finished_at: float = 0.0
    cancelled: bool = False  # asked to stop while running: it finishes, but its result is thrown away
    done: threading.Event = field(default_factory=threading.Event)


class JobQueue:
    def __init__(self, limiter, max_running: int = 1, max_waiting: int = 5,
                 keep_seconds: float = KEEP_SECONDS, clock: Callable[[], float] = time.time) -> None:
        self.limiter, self.max_waiting, self.keep_seconds, self.clock = limiter, max_waiting, keep_seconds, clock
        self.cond = threading.Condition()
        self.waiting: deque[Job] = deque()
        self.jobs: dict[str, Job] = {}
        for n in range(max_running):
            threading.Thread(target=self._work, name=f"ai-worker-{n}", daemon=True).start()

    def submit(self, uid: str, run: Callable[[], dict]) -> Job:
        """Puts a request in line, or raises the HTTP error to show: the daily limit, a request already in line, or a full line."""
        usage = self.limiter.usage(uid)
        if usage["remaining"] <= 0:
            raise HTTPException(429, f"Daily limit of {usage['limit']} AI requests reached. Try again tomorrow.")
        with self.cond:
            self._purge()
            if any(j.uid == uid and j.status in ("waiting", "running") for j in self.jobs.values()):
                raise HTTPException(429, ACTIVE)
            if len(self.waiting) >= self.max_waiting:
                raise HTTPException(429, BUSY)
            job = Job(uuid.uuid4().hex, uid, run)
            self.jobs[job.id] = job
            self.waiting.append(job)
            self.cond.notify()
            return job

    def get(self, job_id: str, uid: str) -> Job | None:
        """The job, only for the person who made it."""
        with self.cond:
            self._purge()
            job = self.jobs.get(job_id)
            return job if job and job.uid == uid else None

    def position(self, job: Job) -> int:
        """1 for the next one to run, 0 once it is running or finished."""
        with self.cond:
            return self.waiting.index(job) + 1 if job in self.waiting else 0

    def cancel(self, job_id: str, uid: str) -> Job | None:
        """Takes a waiting job out of the line (no cost). A running one cannot be stopped: it is let finish and its result dropped."""
        with self.cond:
            job = self.jobs.get(job_id)
            if not job or job.uid != uid:
                return None
            if job.status == "waiting":
                self.waiting.remove(job)
                job.status, job.finished_at = "cancelled", self.clock()
                job.done.set()
            elif job.status == "running":
                job.cancelled = True
            return job

    def _purge(self) -> None:
        now = self.clock()
        for job_id in [i for i, j in self.jobs.items() if j.finished_at and now - j.finished_at > self.keep_seconds]:
            del self.jobs[job_id]

    def _work(self) -> None:
        while True:
            with self.cond:
                while not self.waiting:
                    self.cond.wait()
                job = self.waiting.popleft()
                job.status = "running"
            self._run(job)

    def _run(self, job: Job) -> None:
        result, error = None, None
        try:
            self.limiter.start(job.uid)  # the request is counted here, when it really starts
        except HTTPException as problem:
            error = (problem.status_code, str(problem.detail))
        else:
            try:
                result = job.run()
            except HTTPException as problem:
                error = (problem.status_code, str(problem.detail))
            except Exception:
                log.exception("AI request failed")
                error = (500, FAILED)
            finally:
                self.limiter.finish(job.uid)
        with self.cond:
            job.finished_at = self.clock()
            if job.cancelled:
                job.status = "cancelled"
            elif error:
                job.status, job.error = "failed", error
            else:
                job.status, job.result = "done", result
        job.done.set()
