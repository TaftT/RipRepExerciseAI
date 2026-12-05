"""Embed all RepDB exercises and rebuild the local persistent Chroma collection.

`--metadata-only` refreshes stored metadata; `--to-mongo` copies the Chroma collection into MongoDB Atlas.
"""

from __future__ import annotations

import sys
import time
from urllib.error import HTTPError

import chromadb

from exerciseai import config, corpus, embeddings, store

BATCH_SIZE = 32
BUILD_NAME = f"{store.COLLECTION_NAME}_build"
BACKUP_NAME = f"{store.COLLECTION_NAME}_backup"


def to_mongo() -> None:
    """Copy the exercises into Atlas.

    With EMBEDDING_PROVIDER=golem the stored vectors are copied (no embedding calls). With gemini, the stored
    texts are embedded again with Gemini into the separate Gemini collection; the Golem collection is not touched.
    """
    from exerciseai import store_mongo

    if config.EMBEDDING_PROVIDER == "golem":
        data = store.open_collection().get(include=["documents", "metadatas", "embeddings"])
        vectors = [[float(x) for x in vector] for vector in data["embeddings"]]
    else:
        exercises = corpus.load_exercises()
        data = {"ids": [e["id"] for e in exercises], "documents": [corpus.document_text(e) for e in exercises],
                "metadatas": [corpus.metadata(e) for e in exercises]}
        vectors = []
        for start in range(0, len(data["ids"]), BATCH_SIZE):
            texts = [embeddings.DOCUMENT_PREFIX + d for d in data["documents"][start : start + BATCH_SIZE]]
            for attempt in range(6):  # Gemini's free tier limits requests per minute: wait and try again
                try:
                    vectors += embeddings.embed(texts)[0]
                    break
                except HTTPError as error:
                    if error.code != 429 or attempt == 5:
                        raise
                    time.sleep(15 * (attempt + 1))
            time.sleep(4.5)
            print(f"embedded {len(vectors)}/{len(data['ids'])}")
    records = [
        {"_id": item_id, "document": document, "metadata": metadata, "embedding": vector}
        for item_id, document, metadata, vector in zip(data["ids"], data["documents"], data["metadatas"], vectors, strict=True)
    ]
    coll = store_mongo.collection()
    coll.delete_many({})
    coll.insert_many(records)
    coll.database[store_mongo.INFO_NAME].replace_one({"_id": "ingest"}, {
        "_id": "ingest", "corpus_sha256": corpus.corpus_sha256(), "embedding_model": config.EMBEDDING_MODEL,
        "vector_dimensions": embeddings.DIMENSIONS, "derived_rules": corpus.DERIVED_RULES_VERSION,
    }, upsert=True)
    store_mongo.ensure_index()
    print(f"copied {len(records)} exercises to Atlas ({config.MONGODB_DB}.{store_mongo.COLLECTION_NAME}); index {store_mongo.INDEX_NAME} is queryable")


def main() -> None:
    if "--to-mongo" in sys.argv:
        to_mongo()
        return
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
