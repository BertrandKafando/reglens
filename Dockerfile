# RegLens API + built web chat in one image. CPU only (embeddings, re-ranker);
# vLLM runs elsewhere on a GPU and is reached over HTTP (VLLM_BASE_URL).

# --- web chat: static build ---------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

# --- API ---------------------------------------------------------------------------
FROM python:3.11-slim AS api
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/data/hf \
    REGLENS_WEB_DIST=/app/web/dist
# libgl/libglib: OpenCV, used by Docling's OCR fallback.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

# Dependencies first (cached layer), then the project.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src/ src/
RUN uv sync --frozen --no-dev
# Fail the build, not the first request, if the ML stack does not import (e.g. a torch /
# torchvision build mismatch).
RUN python -c "import sentence_transformers, docling.document_converter, reglens.api.app"

COPY config/groups.yaml config/
COPY corpus/manifest.yaml corpus/
COPY corpus/internal/ corpus/internal/
COPY eval/ eval/
COPY --from=web /web/dist web/dist

RUN useradd --create-home --uid 1000 reglens \
    && mkdir -p /data/hf /app/.cache /app/corpus/raw \
    && chown -R reglens /data /app/.cache /app/corpus
USER reglens

EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=120s \
    CMD curl -fsS http://localhost:8080/health || exit 1
CMD ["uvicorn", "reglens.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
