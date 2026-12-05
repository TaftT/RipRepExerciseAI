"""Settings loaded from the environment (.env is gitignored).

LLM_PROVIDER picks the chat model: "golem" (default) or "gemini". EMBEDDING_PROVIDER picks the embedding model the
same way. Stored vectors belong to one embedding model, so the Chroma collection (Golem) and the Gemini Atlas
collection are separate; changing the embedding model means re-embedding the corpus.
"""

import os

from dotenv import load_dotenv

load_dotenv()

GOLEM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
GOLEM_MODEL = os.getenv("LLM_MODEL", "")
GOLEM_API_KEY = os.getenv("LLM_API_KEY", "")

PROVIDER = os.getenv("LLM_PROVIDER", "golem").strip().lower()
if PROVIDER == "golem":
    LLM_BASE_URL, LLM_MODEL, LLM_API_KEY = GOLEM_BASE_URL, GOLEM_MODEL, GOLEM_API_KEY
elif PROVIDER == "gemini":
    LLM_BASE_URL = os.getenv("GEMINI_LLM_BASE_URL", "").rstrip("/")
    LLM_MODEL = os.getenv("GEMINI_LLM_MODEL", "")
    LLM_API_KEY = os.getenv("GEMINI_LLM_API_KEY", "")
else:
    raise ValueError(f"LLM_PROVIDER must be 'golem' or 'gemini', not {PROVIDER!r}")

# Minimum seconds between chat calls. Gemini's free tier answers 429 with "limit: 15" requests (taken to be per
# minute: spacing calls 4.5 s apart ended the errors); Golem has no such limit. Override with LLM_MIN_INTERVAL_S.
MIN_CALL_INTERVAL_S = float(os.getenv("LLM_MIN_INTERVAL_S", "4.5" if PROVIDER == "gemini" else "0"))

# Golem serves embeddings through the same OpenAI-compatible API. Gemini embeddings are asked for 768 dimensions.
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "golem").strip().lower()
if EMBEDDING_PROVIDER == "golem":
    EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", GOLEM_BASE_URL).rstrip("/")
    EMBEDDING_API_KEY = GOLEM_API_KEY
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "EmbeddingGemma-2")
elif EMBEDDING_PROVIDER == "gemini":
    EMBEDDING_BASE_URL = os.getenv("GEMINI_LLM_BASE_URL", "").rstrip("/")
    EMBEDDING_API_KEY = os.getenv("GEMINI_LLM_API_KEY", "")
    EMBEDDING_MODEL = os.getenv("GEMINI_LLM_EMBEDDING_MODEL", "")
else:
    raise ValueError(f"EMBEDDING_PROVIDER must be 'golem' or 'gemini', not {EMBEDDING_PROVIDER!r}")

# Which vector store answers exercise searches: "chroma" (local, default, used by tests and evaluation) or "mongo".
VECTOR_STORE = os.getenv("VECTOR_STORE", "chroma").strip().lower()
if VECTOR_STORE not in ("chroma", "mongo"):
    raise ValueError(f"VECTOR_STORE must be 'chroma' or 'mongo', not {VECTOR_STORE!r}")
MONGODB_DB = os.getenv("MONGODB_DB", "exerciseai")


def mongo_uri() -> str:
    """The Atlas connection string with the username and password filled in (never printed or logged)."""
    from urllib.parse import quote_plus

    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise RuntimeError("MONGODB_URI is not set")
    user, password = os.getenv("MONGODB_USERNAME", ""), os.getenv("MONGODB_PASSWORD", "")
    for placeholder, value in (("<db_username>", user), ("<username>", user), ("<db_password>", password), ("<password>", password)):
        uri = uri.replace(placeholder, quote_plus(value))
    return uri
