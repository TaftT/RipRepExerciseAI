# The hosted workout server (Cloud Run). Build with: gcloud run deploy --source .
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY exerciseai ./exerciseai
COPY server ./server
# The server reads the exercise list (ids, equipment, and so on) at start; see .dockerignore for what stays out.
COPY data/raw ./data/raw

ENV PATH="/app/.venv/bin:$PATH" SERVER_STATE=firestore VECTOR_STORE=mongo \
    LLM_PROVIDER=gemini EMBEDDING_PROVIDER=gemini EXERCISEAI_LOG=1
CMD exec uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-8080}
