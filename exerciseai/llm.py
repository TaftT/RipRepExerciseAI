"""Thin chat wrapper for the Golem gateway. Returns usage so every call can be tracked."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import config
from .throttle import Throttle

RETRIES = 3
THROTTLE = Throttle(config.MIN_CALL_INTERVAL_S)  # shared with the planner calls (see agent.default_plan_fn)


@dataclass(frozen=True)
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    model: str
    purpose: str = ""


def retry_delay(error: HTTPError, attempt: int) -> float:
    """Seconds to wait before retrying: the server's Retry-After if it sent one, else longer for a rate limit (429)."""
    header = error.headers.get("Retry-After") if error.headers else None
    try:
        return min(60.0, max(1.0, float(header)))
    except (TypeError, ValueError):
        return 15.0 * (attempt + 1) if error.code == 429 else 2.0 * (attempt + 1)


def chat(messages: list[dict], purpose: str = "", max_tokens: int = 500, temperature: float = 0.0) -> LLMResult:
    body = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    request = Request(
        f"{config.LLM_BASE_URL}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {config.LLM_API_KEY}"},
        method="POST",
    )
    started = time.monotonic()
    for attempt in range(RETRIES + 1):
        THROTTLE.wait()
        try:
            with urlopen(request, timeout=60) as response:
                result = json.load(response)
            break
        except HTTPError as error:  # 429 and 503 are temporary ("high demand"); anything else is a real error
            if error.code not in (429, 503) or attempt == RETRIES:
                raise
            time.sleep(retry_delay(error, attempt))
        except (TimeoutError, URLError, ConnectionError):  # a slow or dropped connection is worth another try too
            if attempt == RETRIES:
                raise
            time.sleep(2.0 * (attempt + 1))
    usage = result.get("usage", {})
    return LLMResult(
        text=result["choices"][0]["message"].get("content") or "",
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        seconds=round(time.monotonic() - started, 3),
        model=config.LLM_MODEL,
        purpose=purpose,
    )
