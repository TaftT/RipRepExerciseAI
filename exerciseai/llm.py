"""Thin chat wrapper for the Golem gateway. Returns usage so every call can be tracked."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.request import Request, urlopen

from . import config


@dataclass(frozen=True)
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    model: str
    purpose: str = ""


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
    with urlopen(request, timeout=120) as response:
        result = json.load(response)
    usage = result.get("usage", {})
    return LLMResult(
        text=result["choices"][0]["message"]["content"] or "",
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        seconds=round(time.monotonic() - started, 3),
        model=config.LLM_MODEL,
        purpose=purpose,
    )
