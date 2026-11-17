"""Embedding calls through the Golem gateway (OpenAI-compatible /embeddings)."""

from __future__ import annotations

import json
from urllib.request import Request, urlopen

from . import config

DIMENSIONS = 768
DOCUMENT_PREFIX = "title: none | text: "
QUERY_PREFIX = "task: search result | query: "


def embed(inputs: list[str]) -> tuple[list[list[float]], int]:
    request = Request(
        f"{config.EMBEDDING_BASE_URL}/embeddings",
        data=json.dumps({"model": config.EMBEDDING_MODEL, "input": inputs}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.EMBEDDING_API_KEY}",
        },
        method="POST",
    )
    with urlopen(request, timeout=120) as response:
        result = json.load(response)
    rows = sorted(result["data"], key=lambda row: row["index"])
    vectors = [row["embedding"] for row in rows]
    if len(vectors) != len(inputs) or any(len(v) != DIMENSIONS for v in vectors):
        raise RuntimeError(f"expected {len(inputs)} vectors of {DIMENSIONS} dimensions")
    return vectors, result.get("usage", {}).get("total_tokens", 0)


def embed_documents(texts: list[str]) -> tuple[list[list[float]], int]:
    return embed([DOCUMENT_PREFIX + text for text in texts])


def embed_query(query: str) -> list[float]:
    return embed([QUERY_PREFIX + query])[0][0]
