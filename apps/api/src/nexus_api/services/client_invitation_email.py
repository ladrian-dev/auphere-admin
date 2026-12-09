"""El correo de invitación a la consola de un cliente — spec 030 (R1.4) y
spec 051 (``client_invite``).

Va con el enlace completo (``console_link`` + ``/invite/{token}``) y dice de qué
negocio es. No lleva el nombre del partner: la persona entra en la consola de
su negocio, y quién se la vende no le cambia nada. Por eso este módulo ni
siquiera lo recibe.

El texto vive en la plantilla de Resend; aquí van el asunto, en el idioma de la
cuenta de la persona si ya tiene una (``send_localized`` lo consulta), y las
tres variables del catálogo. El correo es **del cliente** (garantía 6): quien
llama pasa su ``tenant_id``, que es lo que el registro del envío lleva.

Spec 091 (6.6, research D10): ``EXPIRES_ON`` es el día de la caducidad **en la
zona del negocio** invitado, no el de UTC: una invitación que caduca a las 01:00
UTC caduca la víspera en Caracas.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime

import sqlalchemy as sa
import structlog

log = structlog.get_logger(__name__)


async def _expires_on(expires_at: datetime, tenant_id: uuid.UUID) -> date:
    """El día de ``expires_at`` en la zona del negocio. ``tenants`` es de la
    plataforma (sin RLS): se lee por su id, el del negocio al que va el correo.
    Sin negocio, con una zona que no existe o si la lectura falla, el día UTC de
    siempre: la fecha nunca para el envío."""
    from nexus_api.db.base import get_sessionmaker
    from nexus_api.db.models import Tenant
    from nexus_api.services.business.clock import BusinessClock

    try:
        async with get_sessionmaker()() as session:
            zone = await session.scalar(sa.select(Tenant.timezone).where(Tenant.id == tenant_id))
    except Exception as exc:  # la fecha no para el envío
        log.warning(
            "client_invitation.zone_read_failed",
            tenant_id=str(tenant_id),
            error_kind=type(exc).__name__,
        )
        zone = None
    if expires_at.tzinfo is None:  # un instante sin zona es UTC, como en la base
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at.astimezone(BusinessClock.of(zone, country=None).zone).date()


async def send_client_invitation(
    *,
    email: str,
    client_name: str,
    accept_path: str,
    expires_at: datetime,
    tenant_id: uuid.UUID,
    client_ref: str | None = None,
) -> bool:
    from nexus_api.services.email import send_localized
    from nexus_api.services.email_catalog import EmailKind, console_link, format_day

    expires_on = await _expires_on(expires_at, tenant_id)

    def compose(locale: str) -> tuple[str, Mapping[str, str]]:
        subject = (
            f"Your access to the {client_name} console is ready"
            if locale == "en"
            else f"Ya puedes acceder a la consola de {client_name}"
        )
        return subject, {
            "CLIENT_NAME": client_name,
            "EXPIRES_ON": format_day(expires_on, locale),
            "ACCEPT_URL": console_link(accept_path),
        }

    return await send_localized(
        EmailKind.CLIENT_INVITE,
        to=email,
        compose=compose,
        tenant_id=tenant_id,
        client_ref=client_ref,
    )
