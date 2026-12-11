#!/usr/bin/env bash
#
# Railway release command for the ``nexus-api`` service.
#
# Runs once per deploy, BEFORE the web service rolls. A non-zero exit
# aborts the cutover — the previous revision keeps serving traffic. So
# this script must be safe to re-run on the same database (idempotent)
# and fail loudly on real problems.
#
# Steps:
#   1. ``alembic upgrade head`` — owns the application's ``public``
#      schema and creates the ``auth`` namespace (migration 0011).
#   2. Sembrar el catálogo de conectores (idempotente).
#   3. Spec 048 (requirement 3): the automatic pass to Reservas. Every client
#      whose agents still name ``booking.*`` gets Reservas (if it had none),
#      a published version with ``reservas.*`` and its future appointments.
#      Each client in its own transaction, under its RLS; one that fails is
#      rolled back alone and logged (``reservations.auto_pass_failed``); the
#      summary is ``reservations.auto_pass_done``. It NEVER aborts the deploy:
#      the runtime still runs ``booking.*`` for whoever keeps it. Idempotent:
#      a client that already passed is skipped. RUNBOOK.md, «Paso automático
#      a Reservas».
#
# Env vars:
#   NEXUS_DATABASE_URL_DIRECT — la base REAL, y la que usa todo lo que corre
#                         aquí. Esta tarea es un ``run-task`` suelto que no
#                         está inscrito en el namespace de Service Connect, así
#                         que el nombre del pooler NO le resuelve. Lo aprendimos
#                         el 2026-10-03 abortando todos los despliegues del día.
#   NEXUS_DATABASE_URL  — tráfico de la aplicación; con PgBouncer delante
#                         apunta al pooler. Aquí solo sirve de respaldo, para
#                         los entornos sin pooler (dev, tests).
#                         Ambas aceptan las formas postgresql:// y
#                         postgresql+asyncpg:// (config.py normaliza).
#
# Block I delivery. See apps/api/RUNBOOK.md for failure handling.

set -euo pipefail

# Spec 099 (2.1): cada paso, una línea JSON con los campos de la cadena de logs
# (``event``, ``level``, ``timestamp``, ``version``), y no un ``echo`` suelto.
log_event() {
  printf '{"event":"%s","level":"info","timestamp":"%s","version":"%s"}\n' \
    "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${NEXUS_GIT_SHA:-unknown}"
}

cd /app/apps/api

log_event release.alembic_upgrade_started
alembic upgrade head

# ADR-034: aquí iba la etapa de Drizzle (aplicar ``apps/admin/drizzle/*.sql``
# y llevar la cuenta en ``auth.__drizzle_applied``). Se ha ido con Better
# Auth: la identidad del panel vive ahora en ``operator_auth``, que es una
# migración de Alembic como cualquier otra. El esquema ``auth`` y su tabla
# de marcas se quedan donde están —no estorban y son el registro de qué
# hubo— pero ya no los toca nadie.

log_event release.seed_connectors_started
# Block L — apply Connector seed YAMLs. Idempotente. Va a la base DIRECTA,
# igual que Alembic: aquí el nombre del pooler no resuelve.
python /app/apps/api/scripts/seed_connectors.py

# Spec 048, requirement 3 (amended 2026-11-10): a deploy never switches
# Reservas on nor publishes an agent. Here ran ``pass_booking_to_reservas.py``,
# which turned Reservas on for every client whose agents named ``booking.*``
# and published their versions without the test gate. Reservas is switched on
# by hand, client by client (Acceso, or «Gestiona citas» on an agent); the
# script stays as an operator tool that is only run on purpose.

log_event release.done
