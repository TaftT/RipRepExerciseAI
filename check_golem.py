"""Check that the Golem gateway serves our chat and embedding models. Never prints the API key."""

from __future__ import annotations

import json
import sys
from urllib.request import Request, urlopen

from exerciseai import config


def call(url: str, payload: dict | None = None, key: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def step(name: str, fn) -> None:
    try:
        print(f"[ok]   {name}: {fn()}")
    except Exception as error:
        print(f"[FAIL] {name}: {type(error).__name__}: {error}")
        sys.exit(1)


def models_available() -> str:
    models = call(f"{config.GOLEM_BASE_URL}/models", key=config.GOLEM_API_KEY)["data"]
    ids = [m["id"] for m in models]
    for needed in (config.GOLEM_MODEL, config.EMBEDDING_MODEL):
        if needed not in ids:
            raise RuntimeError(f"{needed!r} not listed; available: {ids}")
    return f"chat={config.GOLEM_MODEL} embedding={config.EMBEDDING_MODEL}"


def embed_dimension() -> str:
    body = {"model": config.EMBEDDING_MODEL, "input": ["a dumbbell shoulder press"]}
    result = call(f"{config.EMBEDDING_BASE_URL}/embeddings", body, config.GOLEM_API_KEY)
    return f"{len(result['data'])} vector, {len(result['data'][0]['embedding'])} dimensions"


def chat_roundtrip() -> str:
    body = {
        "model": config.GOLEM_MODEL,
        "messages": [{"role": "user", "content": "Reply with the single word OK."}],
        "max_tokens": 20,
        "temperature": 0,
    }
    result = call(f"{config.GOLEM_BASE_URL}/chat/completions", body, config.GOLEM_API_KEY)
    reply = result["choices"][0]["message"]["content"].strip()
    return f"reply={reply!r} usage={result.get('usage')}"


if __name__ == "__main__":
    step("models listed", models_available)
    step("embedding call", embed_dimension)
    step("chat call", chat_roundtrip)
