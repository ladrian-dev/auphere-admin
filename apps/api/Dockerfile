# syntax=docker/dockerfile:1.7
#
# Multi-package monorepo image for the FastAPI backend.
#
# Build context MUST be the project root (``docker-compose.yml`` already
# sets ``context: .`` and ``dockerfile: apps/api/Dockerfile``; Railway
# uses the same root via ``railway.toml``).
#
# Block F made ``apps/api`` depend on ``apps/channels`` for the YCloud
# webhook adapter.

# ──────────────────────────────────────────────────────────────────────
# Stage 1 — builder
#   Installs uv + project sources + resolves the editable path sources
#   into ``/install``. Layers are ordered so dependency-only changes
#   invalidate as little as possible.
# ──────────────────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.4

# Copy each package's pyproject + src so uv can resolve the editable
# path sources. Dependency order:
#  - leaf packages first (nexus-channels, nexus-ucm-schema, nexus-mcp,
#    nexus-worker — these have no inter-deps on nexus-api),
#  - then nexus-api itself which path-depends on the four above.
COPY apps/channels/pyproject.toml /build/apps/channels/pyproject.toml
COPY apps/channels/src /build/apps/channels/src

# ADR-020 Fase 5 closure: the QA Playground runs the agent graph
# in-process from nexus-api, so the worker / mcp / ucm-schema packages
# need to land in the production image too (they were dev-only before).
COPY packages/ucm-schema/py /build/packages/ucm-schema/py
COPY apps/mcp/pyproject.toml /build/apps/mcp/pyproject.toml
COPY apps/mcp/src /build/apps/mcp/src
COPY apps/worker/pyproject.toml /build/apps/worker/pyproject.toml
COPY apps/worker/src /build/apps/worker/src
# The admin's ``/admin/skills/available`` endpoint reads SKILL.md
# frontmatter from this directory at request time so the operator's
# skill picker shows real metadata (name, description, version) for
# each bundled skill. Without this layer the endpoint returns ``[]``
# and the picker renders "No hay Anthropic Skills bundleadas en este
# deploy" even though the skills exist in Anthropic's workspace.
COPY apps/worker/skills /build/apps/worker/skills

COPY apps/api/pyproject.toml /build/apps/api/pyproject.toml
COPY apps/api/uv.lock /build/apps/api/uv.lock
COPY apps/api/src /build/apps/api/src
COPY apps/api/alembic.ini /build/apps/api/alembic.ini
COPY apps/api/alembic /build/apps/api/alembic
COPY apps/api/scripts /build/apps/api/scripts

WORKDIR /build/apps/api
# Versions come from ``uv.lock`` — the ones CI tests — not from a fresh
# resolution at build time. Resolving on every build had drifted the image
# 123 of 148 packages away from the lock by 2026-10-22: LiteLLM 1.106 broke
# every agent turn with tools and Composio 0.28 left connectors without
# tools. ``--locked`` fails the build if the lock no longer matches the
# pyprojects (``--frozen`` would export it as is and drop a new dependency).
# ``--no-editable`` forces the path-source deps (nexus-worker, nexus-mcp,
# nexus-ucm-schema, nexus-channels) to be installed as regular wheels
# into ``site-packages``, NOT as ``.pth`` pointers back to /build/...
# Otherwise the runtime stage can't find them after stripping /build.
RUN uv export --locked --no-dev --no-emit-project --no-hashes -o /tmp/requirements.txt \
    && uv pip install --system --no-cache-dir --no-editable -r /tmp/requirements.txt \
    && uv pip install --system --no-cache-dir --no-editable --no-deps .
# Fail the build if the LiteLLM installed crashes on any call with tools
# (1.106.0 did, needing ``mcp``). Local call to a closed port; nothing
# leaves the build.
RUN python -m nexus_api.core.litellm_smoke

# ──────────────────────────────────────────────────────────────────────
# Stage 2 — runtime
#   Slim image, non-root user, ``psql`` for release commands.
# ──────────────────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Spec 031: the commit this image was built from, read by the operator
# panel's Estado page (GET /admin/instance). The deploy workflows pass it.
ARG NEXUS_GIT_SHA=unknown
ENV NEXUS_GIT_SHA=$NEXUS_GIT_SHA

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    NEXUS_ENVIRONMENT=production

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-client \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid 10001 --home-dir /app --shell /usr/sbin/nologin nexus

# Copy installed site-packages + console scripts from the builder.
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Application source — the package is installed via ``uv pip install``
# above, but Alembic + scripts read paths off ``apps/api`` directly.
# ucm-schema lives outside /apps; the editable install in the builder
# stage points at /build/packages, so we must mirror that path in the
# runtime stage or the import fails at first use.
COPY --from=builder /build/apps /app/apps
COPY --from=builder /build/packages /app/packages

# Scripts operacionales de repo-raíz (seed sintético de staging, WP-25):
# corren como task ECS efímera con la task def de migración y un command
# override — p. ej. ``python /app/scripts/seed_synthetic.py --wipe``.
COPY scripts /app/scripts

# El documento de capacidades y límites del Companion (CO-08, §5 de
# CONTRACT-V2). Es la fuente que sirve ``GET /console/capabilities``, así
# que tiene que viajar en la imagen: sin él la herramienta falla y el
# Companion —correctamente— no afirma qué existe y qué no. Vive en
# ``docs/`` porque es un documento que se edita a mano y se revisa como
# documentación, no como código.
COPY docs/companion/capabilities.yaml /app/docs/companion/capabilities.yaml

WORKDIR /app/apps/api

ENV PYTHONPATH=/app/apps/api/src:/app/apps/channels/src:/app/apps/worker/src:/app/apps/mcp/src:/app/packages/ucm-schema/py/src
ENV PATH=/usr/local/bin:$PATH

USER nexus

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl --silent --fail http://127.0.0.1:8000/health/live || exit 1

CMD ["uvicorn", "nexus_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
