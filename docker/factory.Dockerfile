# One image for every factory service (web, worker, broker, reaper).
# Build from the repository root:  docker build -f docker/factory.Dockerfile -t factory:latest .
# The `dev` target adds the test tools:  docker build --target dev -t factory:dev ...
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FACTORY_DATA_DIR=/data \
    FACTORY_WORKSPACES_DIR=/workspaces \
    FACTORY_CONFIG_DIR=/app/config

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 factory \
    && mkdir -p /app /data /workspaces \
    && chown -R factory:factory /app /data /workspaces

WORKDIR /app
COPY pyproject.toml ./
COPY factory ./factory
RUN pip install .

COPY config ./config
COPY templates ./templates
COPY fixtures ./fixtures
COPY scripts ./scripts
COPY benchmarks ./benchmarks
RUN chown -R factory:factory /app

USER factory
EXPOSE 8000
CMD ["python", "-m", "factory.web"]

# Test tools (pytest, ruff): used by `docker compose run` rehearsals and CI.
FROM base AS dev
USER root
RUN pip install ".[dev]"
USER factory
