"""«Completar con el constructor» — spec 047, T098 (requisito 18; ``console-api.md`` §3).

``POST /clients/{ref}/business/builder`` [``clients:write``] → ``202 {job_id}``.
El trabajo deja sus propuestas como sugerencias de la ficha («Sugerido ·
confirma»), que se aceptan, editan o descartan una a una con
``POST …/business/suggestions/{id}/decide``, y los agentes que propone en su
resultado, sin crearlos.

Spec 084 (requisito 4): con ``{"only": "faq"}`` es «Sugerir otra» — el mismo trabajo,
pedido para una sola pregunta frecuente (``progress.input.only``). Con uno así en cola
o en marcha del mismo cliente, devuelve ese y no encola (ni paga) otro.
"""

from __future__ import annotations

import uuid
from typing import Literal

import sqlalchemy as sa
import structlog
from fastapi import APIRouter, Body, Depends, Path, status
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_db_session, get_redis
from nexus_api.core.console_auth import ConsolePrincipal, require_console_principal
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models.jobs import Job
from nexus_api.services import jobs as jobs_service

from .deps import require_build_room, resolve_mapping

log = structlog.get_logger(__name__)

router = APIRouter()

#: Un «Sugerir otra» en cola más viejo que esto no lo cogió nadie: el siguiente clic encola otro.
REUSE_QUEUED_S = 120


class BuilderJobIn(BaseModel):
    """Spec 084: ``only: "faq"`` es «Sugerir otra»; sin cuerpo, la pasada completa."""

    model_config = ConfigDict(extra="forbid")

    only: Literal["faq"] | None = None


class BuilderJobOut(BaseModel):
    job_id: uuid.UUID


@router.post(
    "/clients/{ref}/business/builder",
    response_model=BuilderJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_with_builder(
    ref: str = Path(...),
    body: BuilderJobIn | None = Body(default=None),
    principal: ConsolePrincipal = Depends(require_console_principal("clients:write")),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> BuilderJobOut:
    await require_build_room(principal.partner.id)
    mapping = await resolve_mapping(session, principal, ref)
    only = body.only if body is not None else None
    async with tenant_scoped_session(session, mapping.tenant_id):
        if only == "faq":
            # Dos clics a la vez no encolan dos: el segundo espera y ve el primero.
            await session.execute(
                sa.text(
                    "SELECT pg_advisory_xact_lock(hashtext('faq-one-more'), hashtext(:tenant))"
                ),
                {"tenant": str(mapping.tenant_id)},
            )
            live = await session.scalar(
                sa.select(Job.id)
                .where(
                    Job.tenant_id == mapping.tenant_id,
                    Job.kind == "client_builder",
                    # En marcha, o en cola de hace poco: uno que no cogió nadie (avisar al
                    # worker falló) no se devuelve para siempre.
                    sa.or_(
                        Job.status == "running",
                        sa.and_(
                            Job.status == "queued",
                            Job.created_at
                            > sa.func.now() - sa.text(f"interval '{REUSE_QUEUED_S} seconds'"),
                        ),
                    ),
                    Job.progress["input"]["only"].astext == "faq",
                )
                .order_by(Job.created_at.desc())
                .limit(1)
            )
            if live is not None:
                return BuilderJobOut(job_id=live)
        job = await jobs_service.create_job(
            session, kind="client_builder", created_by=principal.user_id
        )
        if only == "faq":
            job.progress = {
                "step": None,
                "blocks": [],
                "input": {"only": "faq", "reason": "another"},
            }
            await session.flush()
        out = BuilderJobOut(job_id=job.id)
    try:
        await jobs_service.enqueue_job(redis, job)
    except Exception as exc:  # la fila es la verdad
        log.warning("console.client_builder.enqueue_failed", error_kind=type(exc).__name__)
    return out


__all__ = ["router"]
