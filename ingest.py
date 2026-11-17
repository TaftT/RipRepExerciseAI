"""Embed all RepDB exercises and rebuild the local persistent Chroma collection."""

from __future__ import annotations

import sys

import chromadb

from exerciseai import config, corpus, embeddings, store

BATCH_SIZE = 32
BUILD_NAME = f"{store.COLLECTION_NAME}_build"
BACKUP_NAME = f"{store.COLLECTION_NAME}_backup"


def main() -> None:
    if "--metadata-only" in sys.argv:  # a derived rule changed: update stored metadata, keep the vectors
        print(f"refreshed metadata for {store.refresh_metadata()} exercises (no embedding calls)")
        return
    exercises = corpus.load_exercises()
    ids = [e["id"] for e in exercises]
    if len(set(ids)) != len(ids):
        raise RuntimeError("exercise ids must be unique")

    client = chromadb.PersistentClient(path=str(store.CHROMA_PATH))
    for stale in (BUILD_NAME, BACKUP_NAME):
        try:
            client.delete_collection(stale)
        except chromadb.errors.NotFoundError:
            pass
    collection = client.create_collection(
        BUILD_NAME,
        configuration={"hnsw": {"space": "cosine"}},
        metadata={
            "description": "RepDB exercises (English text)",
            "corpus_sha256": corpus.corpus_sha256(),
            "embedding_model": config.EMBEDDING_MODEL,
            "vector_dimensions": embeddings.DIMENSIONS,
            "derived_rules": corpus.DERIVED_RULES_VERSION,
        },
    )

    tokens = 0
    for start in range(0, len(exercises), BATCH_SIZE):
        batch = exercises[start : start + BATCH_SIZE]
        documents = [corpus.document_text(e) for e in batch]
        vectors, used = embeddings.embed_documents(documents)
        tokens += used
        collection.upsert(
            ids=[e["id"] for e in batch],
            documents=documents,
            metadatas=[corpus.metadata(e) for e in batch],
            embeddings=vectors,
        )
        print(f"indexed {start + 1:03d}-{start + len(batch):03d}")

    if collection.count() != len(exercises):
        raise RuntimeError("indexed count does not match the corpus")

    previous = None
    try:
        previous = client.get_collection(store.COLLECTION_NAME, embedding_function=None)
        previous.modify(name=BACKUP_NAME)
    except chromadb.errors.NotFoundError:
        previous = None
    try:
        collection.modify(name=store.COLLECTION_NAME)
    except Exception:
        if previous is not None:
            previous.modify(name=store.COLLECTION_NAME)
        raise
    if previous is not None:
        client.delete_collection(BACKUP_NAME)

    print(f"\ncollection: {store.COLLECTION_NAME}  records: {collection.count()}  distance: cosine")
    print(f"embedding_model: {config.EMBEDDING_MODEL}  dimensions: {embeddings.DIMENSIONS}")
    print(f"embedding_tokens: {tokens}")
    print(f"corpus_sha256: {corpus.corpus_sha256()}")


if __name__ == "__main__":
    main()
