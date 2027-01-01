# syntax=docker/dockerfile:1
# Phase 1 image: planned per DEPLOYMENT.md §4 (python 3.12-slim, uv lock, non-root).
# NOTE: no Docker daemon exists in the dev sandbox, so this file is validated
# in CI (docker build job, green through Phase 7). Run a local build where
# Docker exists before relying on the image locally (see READINESS.md).

FROM python:3.12-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv
RUN addgroup --system app && adduser --system --ingroup app app
WORKDIR /srv
COPY --from=builder /src/.venv /opt/venv
COPY app ./app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/health', timeout=5)"
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
