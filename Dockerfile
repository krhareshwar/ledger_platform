# The base images are arguments so a private registry mirror can be used.
ARG UV_IMAGE=ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ARG RUNTIME_IMAGE=python:3.12-slim-bookworm

# Build stage: install exactly what uv.lock says, without development tools.
FROM ${UV_IMAGE} AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

# Runtime stage: no uv, no tests, no build cache.
FROM ${RUNTIME_IMAGE}
# MALLOC_ARENA_MAX stops glibc keeping a separate memory pool per thread.
ENV PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" MALLOC_ARENA_MAX=2
WORKDIR /app
RUN useradd --system --uid 10001 appuser
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY app ./app
COPY frontend ./frontend
COPY migrations ./migrations
COPY scripts ./scripts
# appuser cannot write .pyc files at runtime, so compile them now.
RUN python -m compileall -q app migrations scripts
USER appuser
EXPOSE 8000
# Liveness only: querying the database every 30 s would stop Neon from ever sleeping.
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s CMD ["python", "-I", "-S", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/health/live\", timeout=2)"]
# Hosts such as Render or Cloud Run set PORT. exec lets Uvicorn receive SIGTERM.
# Uvicorn also reads WEB_CONCURRENCY and FORWARDED_ALLOW_IPS from the environment.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-server-header --ws none --proxy-headers --timeout-graceful-shutdown 30"]
