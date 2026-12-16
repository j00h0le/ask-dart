# The API (task L.14), both pipelines. Build and run commands: docs/COMMANDS.md.
#
# No secrets in the image: keys come from the environment at run time. BGE-M3 is in it, at half precision
# (~1.1 GB; ADR 0081), so a copy that wakes up has nothing to download. Runs locally and on Vercel.
#
# Source: https://docs.astral.sh/uv/guides/integration/docker/ (multi-stage, non-root)

FROM ghcr.io/astral-sh/uv:0.12.18-python3.13-trixie-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-dev --group embed
COPY backend/__init__.py backend/
COPY backend/search/__init__.py backend/search/embed.py backend/search/
RUN .venv/bin/python -c "from backend.search.embed import save_half; save_half('/models/bge-m3')"

# The same Python as the builder's: the environment points at it.
FROM python:3.13-slim-trixie
RUN groupadd --system --gid 999 app \
 && useradd --system --gid 999 --uid 999 --create-home app \
 && install -d -o app -g app /app/data/cache
WORKDIR /app
COPY --from=builder --chown=app:app /models /models
COPY --from=builder /app/.venv .venv
COPY backend backend
# what v1 reads periods and "this year" against: a list of filings, none of the test questions
COPY evals/corpus_snapshot.json evals/
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 BGE_M3_HALF=/models/bge-m3 HF_HUB_OFFLINE=1 PORT=8000
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=2m --start-interval=5s \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=4)"]
# One process: the busy threads are counted in it. Vercel chooses PORT.
CMD ["sh", "-c", "exec uvicorn backend.api.app:app --host 0.0.0.0 --port $PORT"]
