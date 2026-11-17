"""Settings loaded from the environment (.env is gitignored).

LLM_PROVIDER picks the chat model: "golem" (default) or "gemini". Embeddings always use Golem, because the
stored vectors were made with EmbeddingGemma; changing the embedding model means re-ingesting the corpus.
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

# The Golem gateway serves embeddings through the same OpenAI-compatible API.
EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", GOLEM_BASE_URL).rstrip("/")
EMBEDDING_API_KEY = GOLEM_API_KEY
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "EmbeddingGemma-2")
