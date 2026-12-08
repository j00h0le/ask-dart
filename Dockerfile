# The API (task L.14), both pipelines. Build and run commands: docs/COMMANDS.md.
#
# No secrets and no model weights in the image: keys come from the environment at run time, and BGE-M3
# (~2.3 GB) is downloaded to /models at the first start, so mount a volume there to keep it.
#
# Source: https://docs.astral.sh/uv/guides/integration/docker/ (multi-stage, non-root)

FROM ghcr.io/astral-sh/uv:0.12.18-python3.13-trixie-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-dev --group embed

# The same Python as the builder's: the environment points at it.
FROM python:3.13-slim-trixie
RUN groupadd --system --gid 999 app \
 && useradd --system --gid 999 --uid 999 --create-home app \
 && install -d -o app -g app /models /app/data/cache
WORKDIR /app
COPY --from=builder /app/.venv .venv
COPY backend backend
# what v1 reads periods and "this year" against: a list of filings, none of the test questions
COPY evals/corpus_snapshot.json evals/
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HF_HOME=/models
USER app
EXPOSE 8000
# The long start period is the first start's download; later starts take seconds.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15m --start-interval=5s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# One process: the rate limit, the daily cap and the busy threads are counted in it.
CMD ["uvicorn", "backend.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
