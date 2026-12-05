"""Embedding calls through an OpenAI-compatible /embeddings endpoint (Golem or Gemini, see config.EMBEDDING_PROVIDER)."""

from __future__ import annotations

import json
from urllib.request import Request, urlopen

from . import config

DIMENSIONS = 768
# EmbeddingGemma expects these task prefixes; Gemini embeddings are used without them.
GEMMA = config.EMBEDDING_PROVIDER == "golem"
DOCUMENT_PREFIX = "title: none | text: " if GEMMA else ""
QUERY_PREFIX = "task: search result | query: " if GEMMA else ""


def embed(inputs: list[str]) -> tuple[list[list[float]], int]:
    payload = {"model": config.EMBEDDING_MODEL, "input": inputs}
    if not GEMMA:
        payload["dimensions"] = DIMENSIONS
    request = Request(
        f"{config.EMBEDDING_BASE_URL}/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.EMBEDDING_API_KEY}",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        result = json.load(response)
    rows = sorted(result["data"], key=lambda row: row.get("index", 0)) if GEMMA else result["data"]  # Gemini rows have no index
    vectors = [row["embedding"] for row in rows]
    if len(vectors) != len(inputs) or any(len(v) != DIMENSIONS for v in vectors):
        raise RuntimeError(f"expected {len(inputs)} vectors of {DIMENSIONS} dimensions")
    return vectors, result.get("usage", {}).get("total_tokens", 0)


def embed_documents(texts: list[str]) -> tuple[list[list[float]], int]:
    return embed([DOCUMENT_PREFIX + text for text in texts])


def embed_query(query: str) -> list[float]:
    return embed([QUERY_PREFIX + query])[0][0]
