"""Exercise search on MongoDB Atlas Vector Search: the same records and the same filters as the Chroma store."""

from __future__ import annotations

import time
from functools import lru_cache

from pymongo import MongoClient
from pymongo.operations import SearchIndexModel

from . import config, corpus, embeddings

COLLECTION_NAME = "exercises"
INDEX_NAME = "exercise_vectors"
_verified = False
FILTER_FIELDS = ("equipment", "body_part", "difficulty", "tags", "muscles")  # fields a `where` may use


def translate(where: dict | None) -> dict | None:
    """Turn a Chroma-style `where` into an Atlas `$vectorSearch` filter. Only the operators filters.py produces."""
    if where is None:
        return None
    out: dict = {}
    for key, value in where.items():
        if key in ("$and", "$or"):
            out[key] = [translate(part) for part in value]
        elif isinstance(value, dict):
            ((op, arg),) = value.items()
            if op == "$in":
                out[f"metadata.{key}"] = {"$in": list(arg)}
            elif op == "$contains":
                out[f"metadata.{key}"] = {"$eq": arg}
            elif op == "$not_contains":
                out[f"metadata.{key}"] = {"$ne": arg}
            else:
                raise ValueError(f"unsupported filter operator {op!r}")
        else:
            out[f"metadata.{key}"] = {"$eq": value}
    return out


@lru_cache(maxsize=1)
def collection():
    return MongoClient(config.mongo_uri(), serverSelectionTimeoutMS=15000)[config.MONGODB_DB][COLLECTION_NAME]


def index_definition() -> dict:
    return {
        "fields": [
            {"type": "vector", "path": "embedding", "numDimensions": embeddings.DIMENSIONS, "similarity": "cosine"},
            *({"type": "filter", "path": f"metadata.{field}"} for field in FILTER_FIELDS),
        ]
    }


def ensure_index(timeout_s: int = 180) -> None:
    coll = collection()
    if not any(index["name"] == INDEX_NAME for index in coll.list_search_indexes()):
        coll.create_search_index(SearchIndexModel(definition=index_definition(), name=INDEX_NAME, type="vectorSearch"))
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if any(index["name"] == INDEX_NAME and index.get("queryable") for index in coll.list_search_indexes()):
            return
        time.sleep(3)
    raise TimeoutError("the vector index did not become queryable in time; check Atlas")


def check() -> None:
    expected = {"corpus_sha256": corpus.corpus_sha256(), "embedding_model": config.EMBEDDING_MODEL,
                "vector_dimensions": embeddings.DIMENSIONS, "derived_rules": corpus.DERIVED_RULES_VERSION}
    info = collection().database["exercises_info"].find_one({"_id": "ingest"}) or {}
    for field, value in expected.items():
        if info.get(field) != value:
            raise RuntimeError(f"Mongo collection metadata mismatch for {field}; rerun ingest.py --to-mongo")
    if collection().count_documents({}) != len(corpus.load_exercises()):
        raise RuntimeError("Mongo collection size does not match the corpus; rerun ingest.py --to-mongo")


def search(query: str, top_k: int = 5, where: dict | None = None, vector: list[float] | None = None) -> list[dict]:
    if not 1 <= top_k <= 50:
        raise ValueError("top_k must be between 1 and 50")
    global _verified
    if not _verified:
        check()
        _verified = True
    stage = {
        "index": INDEX_NAME, "path": "embedding", "queryVector": vector or embeddings.embed_query(query),
        "limit": top_k, "exact": True,  # 701 vectors: exact search is fast, and a strict filter cannot return too few
    }
    if where is not None:
        stage["filter"] = translate(where)
    rows = collection().aggregate([
        {"$vectorSearch": stage},
        {"$project": {"document": 1, "metadata": 1, "score": {"$meta": "vectorSearchScore"}}},
    ])
    # Atlas cosine scores run 0..1 as (1 + cosine) / 2; convert back so scores match the Chroma store (1 - distance).
    return [{"id": r["_id"], "score": 2 * r["score"] - 1, "metadata": r["metadata"], "document": r["document"]} for r in rows]
