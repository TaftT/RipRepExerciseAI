"""Smoke-test the Gemini API through its OpenAI-compatible endpoint. Never prints the API key.

Reads GEMINI_LLM_BASE_URL, GEMINI_LLM_MODEL, GEMINI_LLM_EMBEDDING_MODEL and GEMINI_LLM_API_KEY from .env.
Checks: chat, tool calling, JSON-only output, embeddings (default size and 768 dimensions).
"""

from __future__ import annotations

import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from dotenv import load_dotenv

load_dotenv()
BASE = os.getenv("GEMINI_LLM_BASE_URL", "").rstrip("/")
MODEL = os.getenv("GEMINI_LLM_MODEL", "")
EMBED = os.getenv("GEMINI_LLM_EMBEDDING_MODEL", "")
KEY = os.getenv("GEMINI_LLM_API_KEY", "")


def post(path: str, payload: dict) -> dict:
    request = Request(
        f"{BASE}{path}", data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"},
    )
    try:
        with urlopen(request, timeout=90) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:400]}") from None


def step(name: str, fn) -> bool:
    started = time.monotonic()
    try:
        print(f"[ok]   {name}: {fn()}  ({time.monotonic() - started:.1f}s)")
        return True
    except Exception as error:
        print(f"[FAIL] {name}: {type(error).__name__}: {error}")
        return False


def chat() -> str:
    result = post("/chat/completions", {"model": MODEL, "temperature": 0, "max_tokens": 50,
                                        "messages": [{"role": "user", "content": "Reply with the single word OK."}]})
    return f"reply={result['choices'][0]['message']['content'].strip()!r} usage={result.get('usage')}"


def tool_call() -> str:
    tool = {"type": "function", "function": {
        "name": "search_exercises", "description": "Search the exercise database.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}
    result = post("/chat/completions", {"model": MODEL, "temperature": 0, "max_tokens": 200, "tools": [tool],
                                        "messages": [{"role": "user", "content": "Find me a core exercise using the tool."}]})
    calls = result["choices"][0]["message"].get("tool_calls") or []
    if not calls:
        raise RuntimeError(f"no tool call returned: {result['choices'][0]['message']}")
    return f"{calls[0]['function']['name']}({calls[0]['function']['arguments']})"


def json_only() -> str:
    result = post("/chat/completions", {"model": MODEL, "temperature": 0, "max_tokens": 300,
                                        "messages": [{"role": "user", "content": 'Reply with only this JSON object and nothing else: {"intent": "workout", "minutes": 20}'}]})
    text = result["choices"][0]["message"]["content"] or ""
    return f"parsed={json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())}"


def embed(**extra) -> str:
    result = post("/embeddings", {"model": EMBED, "input": ["a dumbbell shoulder press"], **extra})
    return f"{len(result['data'])} vector, {len(result['data'][0]['embedding'])} dimensions"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    missing = [n for n, v in {"GEMINI_LLM_BASE_URL": BASE, "GEMINI_LLM_MODEL": MODEL, "GEMINI_LLM_EMBEDDING_MODEL": EMBED,
                              "GEMINI_LLM_API_KEY": KEY}.items() if not v]
    if missing:
        sys.exit(f"missing in .env: {missing}")
    print(f"chat model={MODEL}  embedding model={EMBED}")
    results = [
        step("chat", chat), step("tool calling", tool_call), step("json-only reply", json_only),
        step("embedding (default size)", embed), step("embedding (768 dimensions)", lambda: embed(dimensions=768)),
    ]
    sys.exit(0 if all(results) else 1)
