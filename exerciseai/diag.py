"""Log lines for the hosted server, which writes no run traces. They never hold user text or error messages:
only the kind of error, an HTTP status when there is one, the model name, and counts.

Warnings (failures) always show. The one-line run summary shows when EXERCISEAI_LOG is set (the Dockerfile sets it).
"""

from __future__ import annotations

import logging
import os

from . import config

log = logging.getLogger("exerciseai")
if os.getenv("EXERCISEAI_LOG") and not log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s exerciseai %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def failure(where: str, error: BaseException) -> None:
    status = getattr(error, "code", None)  # HTTPError carries the status code; other errors do not
    log.warning("failure where=%s error=%s%s model=%s", where, type(error).__name__,
                f" status={status}" if isinstance(status, int) else "", config.LLM_MODEL)


def run_summary(outcome: str, seconds: float, tokens: int, tool_calls: int, tool_rounds: int) -> None:
    log.info("run outcome=%s seconds=%.1f tokens=%d tool_calls=%d tool_rounds=%d model=%s",
             outcome, seconds, tokens, tool_calls, tool_rounds, config.LLM_MODEL)
