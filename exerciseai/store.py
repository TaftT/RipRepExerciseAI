"""Open and query the persistent Chroma collection of exercises."""

from __future__ import annotations

from pathlib import Path

import chromadb

from . import config, corpus, embeddings

CHROMA_PATH = Path(__file__).resolve().parent.parent / ".chroma"
COLLECTION_NAME = "exercises"


def open_collection():
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    expected = {
        "corpus_sha256": corpus.corpus_sha256(),
        "embedding_model": config.EMBEDDING_MODEL,
        "vector_dimensions": embeddings.DIMENSIONS,
        "derived_rules": corpus.DERIVED_RULES_VERSION,
    }
    for field, value in expected.items():
        if collection.metadata.get(field) != value:
            raise RuntimeError(f"collection metadata mismatch for {field}; rerun ingest.py (or ingest.py --metadata-only)")
    if collection.count() != len(corpus.load_exercises()):
        raise RuntimeError("collection size does not match the corpus; rerun ingest.py")
    if collection.configuration["hnsw"]["space"] != "cosine":
        raise RuntimeError("collection must use cosine distance; rerun ingest.py")
    return collection


def refresh_metadata() -> int:
    """Rewrite every record's metadata from the corpus without re-embedding (the vectors do not change)."""
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    exercises = corpus.load_exercises()
    if collection.count() != len(exercises):
        raise RuntimeError("collection size does not match the corpus; rerun ingest.py")
    collection.update(ids=[e["id"] for e in exercises], metadatas=[corpus.metadata(e) for e in exercises])
    collection.modify(metadata={**collection.metadata, "derived_rules": corpus.DERIVED_RULES_VERSION})
    return len(exercises)


def search(query: str, top_k: int = 5, where: dict | None = None) -> list[dict]:
    if config.VECTOR_STORE == "mongo":
        from . import store_mongo

        return store_mongo.search(query, top_k, where)
    if not 1 <= top_k <= 50:
        raise ValueError("top_k must be between 1 and 50")
    result = open_collection().query(
        query_embeddings=[embeddings.embed_query(query)],
        n_results=top_k,
        where=where,
        include=["documents", "metadatas", "distances"],
    )
    return [
        {"id": item_id, "score": 1.0 - distance, "metadata": metadata, "document": document}
        for item_id, document, metadata, distance in zip(
            result["ids"][0],
            result["documents"][0],
            result["metadatas"][0],
            result["distances"][0],
            strict=True,
        )
    ]
