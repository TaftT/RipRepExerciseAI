"""Settings loaded from the environment (.env is gitignored)."""

import os

from dotenv import load_dotenv

load_dotenv()

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")

# The Golem gateway serves embeddings through the same OpenAI-compatible API.
EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", LLM_BASE_URL).rstrip("/")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "EmbeddingGemma-2")
