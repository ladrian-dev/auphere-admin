"""El mundo del traslado de un cliente de partner (spec 088, T002).

No es una prueba (sin prefijo ``test_``): lo usan T020-T025, T044, T046 y T060.

Dos partners por mundo, el **origen** y el **destino**, y un cliente del origen
con todo lo que el traslado tiene que llevarse, cerrar o dejar:

- **el origen** cobra de las bolsas (``origin_bags=True``, el partner A' de la
  spec) o con las asignaciones antiguas (una fila en ``partner_allocations`` y
  sin bolsa: el caso de Mouna, el partner A);
- **el destino** cobra de las bolsas: ``console_v2_enabled_at`` puesto y ninguna
  fila en ``partner_allocations``, con saldo comprado para asignar;
- **el cliente** (``tenants.partner_id`` y su vínculo con el origen): una
  conversación con un mensaje marcado, un contacto marcado, un agente marcado,
  un canal y un conector;
- **su persona**: ``client_access``, ``client_memberships``, un teléfono
  (``client_phones``) y una invitación pendiente (``client_invitations``). Desde
  I23 el traslado cierra la membresía, el teléfono y la invitación; solo
  ``client_access`` sigue como estaba. ``add_real_person`` añade una persona con
  cuenta y sesión de verdad;
- **credenciales del origen**: una clave viva, otra rotada con la gracia
  corriendo, una máquina del origen con su ``device_client_links`` y un enlace
  de alta de canal sin usar;
- **la bolsa**, con saldo, solo si el origen cobra de bolsas;
- **lo que la spec deja al origen** (4.3): un aviso de audiencia partner
  ``inbox.waiting`` sin atender, un apunte en ``usage_ledger``, un hilo del
  Companion ligado al cliente y un ticket que nombra la referencia;
- **un aviso de audiencia cliente** con su marca de leído.

Las marcas son cadenas únicas: el barrido de aislamiento (D14) las busca, con el
``tenant_id``, en cada respuesta del origen. Datos sintéticos: ningún teléfono
ni correo real.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.partner_context import apply_partner_to_session
from nexus_api.core.partner_keys import generate_api_key
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import (
    Agent,
    ApiKeyScope,
    Channel,
    ChannelStatus,
    ChannelType,
    ClientInvitation,
    ClientMembership,
    Connector,
    ConsoleNotification,
    ConsoleNotificationRead,
    Conversation,
    ConversationStatus,
    Customer,
    DeviceClientLink,
    MembershipStatus,
    Message,
    MessageDirection,
    MessageStatus,
    Partner,
    PartnerAllocation,
    PartnerApiKey,
    PartnerDevice,
    PartnerMembership,
    PartnerSubscription,
    PartnerTenant,
    PartnerWallet,
    Tenant,
    TenantConnector,
    TenantPlan,
    TenantStatus,
    UsageLedger,
)
from nexus_api.db.models.channel_signup_link import ChannelSignupLink
from nexus_api.db.models.companion import CompanionThread
from nexus_api.repositories.partner_membership import hash_invitation_token
from nexus_api.services.channel_signup_links import hash_token
from nexus_api.services.device_credential import issue_device_token
from tests.conftest import (
    add_client_member,
    add_client_phone,
    console_headers,
    make_client_access,
)

#: Una unidad de moneda en cien milésimas.
UNIT = 100_000
#: Lo que la bolsa del cliente tiene en el origen con bolsas: 20,00 USD.
BAG = 20 * UNIT
#: La contraseña sintética de las cuentas de verdad de estas pruebas.
PASSWORD = "una-contrasena-larga-088"


@dataclass
class Side:
    """Un partner del mundo, con la persona dueña de su consola."""

    partner_id: uuid.UUID
    slug: str
    name: str
    user_id: str

    def headers(self, **kw: Any) -> dict[str, str]:
        return console_headers(user_id=self.user_id, partner_id=self.partner_id, **kw)


@dataclass
class Marks:
    """Las cadenas únicas sembradas en los datos del cliente (D14)."""

    message: str
    contact: str
    agent: str

    def of_the_client(self, tenant_id: uuid.UUID) -> dict[str, str]:
        """El oráculo del barrido: si sale en una respuesta, salió el cliente."""
        return {
            "mensaje": self.message,
            "contacto": self.contact,
            "agente": self.agent,
            "tenant_id": str(tenant_id),
        }


@dataclass
class MoveWorld:
    origin: Side
    dest: Side
    origin_bags: bool
    tenant_id: uuid.UUID
    ref: str
    name: str
    marks: Marks
    agent_id: uuid.UUID
    channel_id: uuid.UUID
    conversation_id: uuid.UUID
    customer_id: uuid.UUID
    connector_slug: str
    person: dict[str, Any]
    phone: dict[str, Any]
    invitation_id: uuid.UUID
    invitation_token: str
    invitation_email: str
    live_key: tuple[uuid.UUID, str]
    grace_key: tuple[uuid.UUID, str]
    device_id: uuid.UUID
    device_token: str
    device_link_id: uuid.UUID
    signup_link_id: uuid.UUID
    signup_token: str
    #: El saldo de la bolsa en el origen; ``None`` sin bolsa.
    bag_micros: int | None
    waiting_notice_id: uuid.UUID
    ledger_key: str
    thread_id: uuid.UUID
    ticket_ref: str
    client_notice_id: uuid.UUID

    def person_web_headers(self, partner_id: uuid.UUID, **kw: Any) -> dict[str, str]:
        """El token de la consola lite con el partner que la web le pondría a la
        persona (``client_memberships.partner_id``, que la BFF lee al entrar)."""
        return console_headers(
            user_id=self.person["user_id"], partner_id=partner_id, role="client", **kw
        )


async def make_side(
    db_session: AsyncSession,
    label: str,
    *,
    bags: bool,
    purchased: int = 100 * UNIT,
    max_clients: int = 10,
) -> Side:
    """Un partner de consola con una persona dueña y saldo comprado en USD.

    ``bags``: cobra de las bolsas (consola nueva y sin asignaciones). Sin bolsas,
    quien lo llama siembra la fila de ``partner_allocations`` del cliente."""
    partner_id = uuid.uuid4()
    slug = f"m088{label}-{partner_id.hex[:8]}"
    name = f"Agencia {label.upper()} {partner_id.hex[:4]}"
    user_id = f"user_088{label}_{partner_id.hex[:8]}"
    db_session.add(
        Partner(
            id=partner_id,
            name=name,
            slug=slug,
            console_enabled=True,
            companion_enabled=True,
            console_v2_enabled_at=datetime.now(UTC),
            max_clients=max_clients,
            weekly_pool_tokens=500_000,
        )
    )
    await db_session.flush()
    db_session.add(
        PartnerSubscription(partner_id=partner_id, tier_code="business", state="current")
    )
    db_session.add(
        PartnerMembership(
            id=uuid.uuid4(),
            partner_id=partner_id,
            user_id=user_id,
            email=f"owner-{label}-{partner_id.hex[:6]}@agencia.test",
            display_name=f"Owner {label.upper()}",
            role="owner",
            status=MembershipStatus.ACTIVE.value,
        )
    )
    await db_session.commit()
    async with db_session.begin():
        await apply_partner_to_session(db_session, partner_id)
        await db_session.execute(
            sa.update(PartnerWallet)
            .where(PartnerWallet.partner_id == partner_id)
            .values(included_remaining=0, purchased_remaining=purchased, currency="USD")
        )
    del bags  # the destination never has allocations; the origin seeds its own
    return Side(partner_id=partner_id, slug=slug, name=name, user_id=user_id)


async def make_client(
    db_session: AsyncSession, side: Side, *, ref: str | None = None, name: str | None = None
) -> tuple[uuid.UUID, str, str]:
    """Un cliente del partner con los dos registros de pertenencia."""
    tenant_id = uuid.uuid4()
    ref = ref or f"cli-088-{tenant_id.hex[:6]}"
    name = name or f"Cliente 088 {tenant_id.hex[:4]}"
    db_session.add(
        Tenant(
            id=tenant_id,
            name=name,
            slug=f"t088-{tenant_id.hex[:10]}",
            plan=TenantPlan.PRO,
            status=TenantStatus.ACTIVE,
            partner_id=side.partner_id,
        )
    )
    await db_session.flush()
    db_session.add(
        PartnerTenant(
            partner_id=side.partner_id,
            external_client_ref=ref,
            tenant_id=tenant_id,
            client_name=name,
        )
    )
    await db_session.commit()
    return tenant_id, ref, name


async def give_bag(partner_id: uuid.UUID, tenant_id: uuid.UUID, amount: int) -> None:
    """Asigna ``amount`` a la bolsa del cliente por el camino de verdad."""
    from nexus_api.services.wallet.bags import assign

    async with get_sessionmaker()() as session, session.begin():
        await apply_partner_to_session(session, partner_id)
        await assign(
            session,
            partner_id=partner_id,
            tenant_id=tenant_id,
            amount=amount,
            idempotency_key=f"seed:{tenant_id}:{uuid.uuid4().hex[:8]}",
            actor="tests:088",
        )


async def move_world(db_session: AsyncSession, *, origin_bags: bool) -> MoveWorld:
    """El mundo entero, con el cliente todavía en el origen."""
    origin = await make_side(db_session, "a" if not origin_bags else "ab", bags=origin_bags)
    dest = await make_side(db_session, "b", bags=True)
    tenant_id, ref, name = await make_client(db_session, origin)
    tag = tenant_id.hex[:8]
    marks = Marks(
        message=f"ZZ088MSG{tag}",
        contact=f"ZZ088CONTACTO{tag}",
        agent=f"ZZ088AGENTE{tag}",
    )
    now = datetime.now(UTC)

    if not origin_bags:
        db_session.add(
            PartnerAllocation(
                partner_id=origin.partner_id, tenant_id=tenant_id, cap=500_000, remaining=500_000
            )
        )

    # Lo del cliente: canal, contacto, conversación con mensaje, agente, conector.
    channel = Channel(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        type=ChannelType.WHATSAPP,
        provider="meta",
        provider_identifier=f"+3460088{uuid.uuid4().int % 10000:04d}",
        config={"phone_number_id": "PN"},
        status=ChannelStatus.ACTIVE,
    )
    customer = Customer(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        identifier=f"+3460099{uuid.uuid4().int % 10000:04d}",
        name=marks.contact,
    )
    db_session.add_all([channel, customer])
    await db_session.flush()
    conversation = Conversation(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        channel_id=channel.id,
        customer_id=customer.id,
        status=ConversationStatus.OPEN,
        last_inbound_at=now - timedelta(minutes=5),
        last_message_at=now - timedelta(minutes=5),
        attended_at=now - timedelta(minutes=5),
        last_attended_inbound_at=now - timedelta(minutes=5),
    )
    db_session.add(conversation)
    await db_session.flush()
    db_session.add(
        Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            direction=MessageDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            content=marks.message,
            created_at=now - timedelta(minutes=5),
        )
    )
    agent = Agent(id=uuid.uuid4(), tenant_id=tenant_id, name=marks.agent, status="active")
    connector = Connector(
        slug=f"conn088{tag}",
        display_name="Conector 088",
        vendor="Pruebas",
        category="crm",
        auth_kind="api_key",
        mcp_server_ref=f"seed:conn088{tag}",
        status="available",
    )
    db_session.add_all([agent, connector])
    await db_session.flush()
    db_session.add(
        TenantConnector(
            tenant_id=tenant_id,
            connector_id=connector.id,
            status="connected",
            credentials_ref={},
            connected_at=now,
        )
    )
    await db_session.commit()

    # La persona del cliente: acceso, membresía, teléfono e invitación pendiente.
    await make_client_access(db_session, partner_id=origin.partner_id, tenant_id=tenant_id)
    person = await add_client_member(db_session, partner_id=origin.partner_id, tenant_id=tenant_id)
    phone = await add_client_phone(db_session, membership_id=person["membership_id"])
    invitation_token = f"inv088-{uuid.uuid4().hex}"
    invitation_email = f"invitada-{tag}@cliente.test"
    invitation = ClientInvitation(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        tenant_id=tenant_id,
        email=invitation_email,
        display_name="Invitada",
        token_hash=hash_invitation_token(invitation_token),
        status="pending",
        invited_by="operator:tests@auphere.com",
        expires_at=now + timedelta(days=7),
    )
    db_session.add(invitation)

    # Credenciales del origen: dos claves, una máquina con su enlace y un alta.
    live, graced = generate_api_key(), generate_api_key()
    live_key = PartnerApiKey(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        tenant_id=tenant_id,
        prefix_snippet=live.prefix_snippet,
        key_hash=live.key_hash,
        scopes=[ApiKeyScope.MESSAGES_SEND.value],
    )
    grace_key = PartnerApiKey(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        tenant_id=tenant_id,
        prefix_snippet=graced.prefix_snippet,
        key_hash=graced.key_hash,
        scopes=[ApiKeyScope.MESSAGES_SEND.value],
        revoked_at=now - timedelta(minutes=1),
        grace_expires_at=now + timedelta(hours=12),
    )
    device = PartnerDevice(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        principal_id=origin.user_id,
        display_name="mac-del-origen",
        hostname="mac-del-origen.local",
        platform="macos",
        last_heartbeat_at=now,
    )
    db_session.add_all([live_key, grace_key, device])
    await db_session.flush()
    device_link = DeviceClientLink(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        device_id=device.id,
        workdir="/Users/origen/cliente",
        created_by=origin.user_id,
    )
    signup_token = f"alta088{uuid.uuid4().hex}"
    signup = ChannelSignupLink(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        token_hash=hash_token(signup_token),
        channel="whatsapp",
        mode="cloud_api",
        created_by=f"partner:{origin.user_id}",
        expires_at=now + timedelta(days=1),
    )
    db_session.add_all([device_link, signup])

    # Lo que la spec deja al origen (4.3) y el aviso de la persona.
    waiting = ConsoleNotification(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        audience="partner",
        kind="inbox.waiting",
        severity="warning",
        external_client_ref=ref,
        payload={"external_client_ref": ref},
        dedupe_key=f"inbox.waiting:{uuid.uuid4()}",
    )
    ledger_key = f"channel:088-{uuid.uuid4().hex[:12]}"
    ledger = UsageLedger(
        partner_id=origin.partner_id,
        tenant_id=tenant_id,
        qty=1_000,
        bucket="purchased",
        kind="debit",
        idempotency_key=ledger_key,
    )
    thread = CompanionThread(
        id=uuid.uuid4(),
        principal_id=origin.user_id,
        partner_id=origin.partner_id,
        tenant_id=tenant_id,
        title="Hilo sobre el cliente",
    )
    client_notice = ConsoleNotification(
        id=uuid.uuid4(),
        partner_id=origin.partner_id,
        audience="client",
        kind="client.balance_low",
        severity="warning",
        external_client_ref=ref,
        payload={"days_left": 3},
    )
    db_session.add_all([waiting, ledger, thread, client_notice])
    await db_session.flush()
    db_session.add(
        ConsoleNotificationRead(notification_id=client_notice.id, user_id=person["user_id"])
    )
    await db_session.commit()

    from tests.integration.console._support_world import seed_ticket

    ticket_ref = await seed_ticket(origin.partner_id, title=f"Duda sobre {ref}")

    bag_micros: int | None = None
    if origin_bags:
        await give_bag(origin.partner_id, tenant_id, BAG)
        bag_micros = BAG

    return MoveWorld(
        origin=origin,
        dest=dest,
        origin_bags=origin_bags,
        tenant_id=tenant_id,
        ref=ref,
        name=name,
        marks=marks,
        agent_id=agent.id,
        channel_id=channel.id,
        conversation_id=conversation.id,
        customer_id=customer.id,
        connector_slug=connector.slug,
        person=person,
        phone=phone,
        invitation_id=invitation.id,
        invitation_token=invitation_token,
        invitation_email=invitation_email,
        live_key=(live_key.id, live.plaintext),
        grace_key=(grace_key.id, graced.plaintext),
        device_id=device.id,
        device_token=issue_device_token(
            device_id=device.id,
            partner_id=origin.partner_id,
            generation=device.credential_generation,
        ),
        device_link_id=device_link.id,
        signup_link_id=signup.id,
        signup_token=signup_token,
        bag_micros=bag_micros,
        waiting_notice_id=waiting.id,
        ledger_key=ledger_key,
        thread_id=thread.id,
        ticket_ref=ticket_ref,
        client_notice_id=client_notice.id,
    )


@dataclass
class RealPerson:
    """Una persona del cliente con cuenta de consola de verdad
    (``console_auth.principals``): su ``user_id`` es el id de la cuenta, tiene una
    sesión web abierta y un teléfono de la app. La de ``move_world`` no tiene
    cuenta: sirve para los tokens, no para sesiones ni para volver a invitarla."""

    account_id: uuid.UUID
    email: str
    membership_id: uuid.UUID
    session_token: str
    phone: dict[str, Any]

    @property
    def user_id(self) -> str:
        return str(self.account_id)

    def web_headers(self, partner_id: uuid.UUID, **kw: Any) -> dict[str, str]:
        return console_headers(user_id=self.user_id, partner_id=partner_id, role="client", **kw)


async def add_real_person(
    db_session: AsyncSession,
    *,
    partner_id: uuid.UUID,
    tenant_id: uuid.UUID,
    label: str = "real",
) -> RealPerson:
    """Cuenta, membresía activa, sesión web y teléfono, por los caminos de verdad
    (``create_account``, ``start_session``, ``client_phones.enroll``)."""
    from nexus_api.services import console_identity

    await db_session.commit()
    email = f"persona-{label}-{tenant_id.hex[:8]}-{uuid.uuid4().hex[:4]}@cliente.test"
    membership_id = uuid.uuid4()
    async with db_session.begin():
        account = await console_identity.create_account(
            db_session, email=email, password=PASSWORD, display_name="Persona 088"
        )
        db_session.add(
            ClientMembership(
                id=membership_id,
                partner_id=partner_id,
                tenant_id=tenant_id,
                user_id=str(account.id),
                email=email,
                display_name="Persona 088",
                status="active",
                invited_by="console:owner@agencia.test",
            )
        )
        await db_session.flush()
        session_token, _expires = await console_identity.start_session(db_session, account)
        account_id = account.id
    phone = await add_client_phone(db_session, membership_id=membership_id)
    return RealPerson(
        account_id=account_id,
        email=email,
        membership_id=membership_id,
        session_token=session_token,
        phone=phone,
    )


async def session_alive(token: str) -> bool:
    """Si la sesión web de ese token sigue valiendo (lo que mira la BFF)."""
    from nexus_api.services import console_identity

    async with get_sessionmaker()() as session, session.begin():
        return await console_identity.resolve_session(session, token) is not None


async def money_operator(db_session: AsyncSession, admin_headers: dict[str, str]) -> dict[str, str]:
    """Las cabeceras del panel con un operador ``admin`` (tiene ``money``)."""
    from tests.integration.console._support_world import make_operator

    operator = await make_operator(db_session, role="admin")
    return {**admin_headers, "X-Operator-Id": str(operator.id)}


async def preview(
    client: Any, headers: dict[str, str], world: MoveWorld, *, to: uuid.UUID | None = None, **q: str
) -> Any:
    params = {"to": str(to or world.dest.partner_id), **q}
    return await client.get(
        f"/admin/tenants/{world.tenant_id}/partner-move", params=params, headers=headers
    )


async def move(
    client: Any,
    headers: dict[str, str],
    world: MoveWorld,
    *,
    to: uuid.UUID | None = None,
    ref: str | None = None,
) -> Any:
    """La vista previa y la confirmación con su huella, como el panel."""
    seen = await preview(client, headers, world, to=to, **({"ref": ref} if ref else {}))
    assert seen.status_code == 200, seen.text
    body = seen.json()
    return await client.post(
        f"/admin/tenants/{world.tenant_id}/partner-move",
        json={
            "to_partner_id": str(to or world.dest.partner_id),
            "external_client_ref": body["ref"],
            "preview_hash": body["preview_hash"],
        },
        headers=headers,
    )


async def links_of(db_session: AsyncSession, tenant_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    rows = await db_session.execute(
        sa.select(PartnerTenant.partner_id, PartnerTenant.external_client_ref).where(
            PartnerTenant.tenant_id == tenant_id
        )
    )
    await db_session.commit()
    return [(r.partner_id, r.external_client_ref) for r in rows]


__all__ = [
    "BAG",
    "PASSWORD",
    "UNIT",
    "Marks",
    "MoveWorld",
    "RealPerson",
    "Side",
    "add_real_person",
    "give_bag",
    "links_of",
    "make_client",
    "make_side",
    "money_operator",
    "move",
    "move_world",
    "preview",
    "session_alive",
]
