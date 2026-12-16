# syntax=docker/dockerfile:1
# Two targets (DESIGN 12.1): `api` (also used by the `ingest` service) and `ui`.
# Base images are pinned by digest; dependencies come from uv.lock only (`uv sync --locked`).
# The embedder model, the ESCO snapshot and the indexes are not in any image: they come from
# the `./data` volume (ADR-008, STATUS Q47).

FROM ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff AS uv

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"
# uid 1000 is the usual first user of a Linux host, so a bind-mounted ./data is writable for
# `ingest` there; Docker Desktop does not care.
RUN groupadd --system --gid 1000 app \
    && useradd --system --uid 1000 --gid 1000 --home-dir /app --no-create-home \
        --shell /usr/sbin/nologin app
WORKDIR /app

FROM base AS api-build
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project --no-default-groups --group ml --group api
COPY src ./src
RUN uv sync --locked --no-default-groups --group ml --group api

FROM base AS api
COPY --from=api-build /app/.venv ./.venv
COPY src ./src
RUN mkdir /app/app-state /app/data \
    && chown app:app /app/app-state
ENV API_HOST=0.0.0.0 \
    DATA_DIR=/app/data \
    STATE_DIR=/app/app-state
USER app
EXPOSE 8000
CMD ["python", "-m", "esco_hr_agent.api.app"]

FROM base AS ui-build
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project --only-group ui

FROM base AS ui
COPY --from=ui-build /app/.venv ./.venv
COPY src ./src
ENV PYTHONPATH=/app/src \
    API_URL=http://api:8000 \
    SAMPLE_CVS_DIR=/app/data/synthetic/cvs
USER app
EXPOSE 8501
CMD ["streamlit", "run", "src/esco_hr_agent/ui/app.py", "--server.address", "0.0.0.0", "--server.headless", "true", "--browser.gatherUsageStats", "false", "--client.toolbarMode", "viewer"]
