"""Las lecturas de la Bandeja — spec 030 (Requisitos 7, 8 y 13).

Todo corre en la transacción del cliente de la sesión (``lite_scope``): la RLS
decide qué filas existen, así que un id de otro cliente no se encuentra y la
respuesta es la misma que para un id que no existe.

Las conversaciones del Playground (el canal ``qa_playground``) son pruebas del
partner, no conversaciones del negocio: no aparecen nunca.
"""

from __future__ import annotations

import base64
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import sqlalchemy as sa
from nexus_channels.meta_social.graph import ATTACHMENT_HOST_SUFFIXES
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from nexus_api.config import get_settings
from nexus_api.db.models import (
    Agent,
    AgentStatus,
    Channel,
    ChannelStatus,
    ChannelType,
    ClientMembership,
    ContactNote,
    Conversation,
    ConversationEvent,
    ConversationEventKind,
    ConversationStatus,
    ConversationTag,
    Customer,
    InboxRead,
    Message,
    MessageDirection,
)
from nexus_api.db.models.conversation import NO_REPLY_REASONS

# El canal del Playground: pruebas del partner, nunca conversaciones del negocio.
# La lista de canales internos es la de la cuota (spec 086, 8.3).
from nexus_api.services.channel_quota import INTERNAL_PROVIDERS
from nexus_api.services.message_view import MessageFacts, MessageView, reaction_emoji, view_of
from nexus_api.services.meta_window import AGENT_WINDOW, person_window

#: La ventana de WhatsApp para escribir sin plantilla (R10.2).
WINDOW = timedelta(hours=24)

Filter = str  # all | unread | waiting | resolved

#: Un número de WhatsApp tal como lo guarda Meta: solo cifras, sin «+».
_DIGITS = re.compile(r"^\+?\d{6,15}$")


def display_handle(identifier: str | None, channel: str | None) -> str:
    """Spec 056 (13.3): cómo se lee el contacto. En WhatsApp es un teléfono y va
    con «+» y su prefijo (Meta lo da sin el «+»); agruparlo pediría
    libphonenumber y queda fuera. En Instagram y Messenger el identificador no es
    un teléfono y sale tal cual."""
    raw = (identifier or "").strip()
    if channel == ChannelType.WHATSAPP.value and _DIGITS.match(raw):
        return raw if raw.startswith("+") else f"+{raw}"
    return raw


def state_of(conversation: Conversation) -> str:
    """D12: ``resolved`` · ``waiting`` · ``person`` · ``agent``."""
    if conversation.status == ConversationStatus.CLOSED:
        return "resolved"
    if conversation.status == ConversationStatus.ESCALATED:
        return "waiting"
    if not conversation.agent_active:
        return "person"
    return "agent"


def unread_expr(user_id: str) -> sa.ColumnElement[bool]:
    """Sin leer para ``user_id``: lo marcó, o hay un entrante posterior a su lectura."""
    read = (
        sa.select(InboxRead.read_at)
        .where(InboxRead.conversation_id == Conversation.id, InboxRead.user_id == user_id)
        .scalar_subquery()
    )
    marked = (
        sa.select(InboxRead.marked_unread)
        .where(InboxRead.conversation_id == Conversation.id, InboxRead.user_id == user_id)
        .scalar_subquery()
    )
    return sa.or_(
        sa.func.coalesce(marked, sa.false()),
        sa.and_(
            Conversation.last_attended_inbound_at.is_not(None),
            Conversation.last_attended_inbound_at
            > sa.func.coalesce(read, sa.text("'-infinity'::timestamptz")),
        ),
    )


def _not_playground() -> sa.ColumnElement[bool]:
    return Channel.provider.not_in(INTERNAL_PROVIDERS)


def _in_inbox() -> sa.ColumnElement[bool]:
    """Spec 045 (R1): la conversación existe para la Bandeja si el agente la
    atiende o la atendió, y no es del Playground. Lo demás —un número que la
    puerta de números permitidos silenció, un envío del sistema que nadie
    contestó— no se lista, no se cuenta y su id responde 404."""
    return sa.and_(_not_playground(), Conversation.attended_at.is_not(None))


def _not_silenced() -> sa.ColumnElement[bool]:
    """Sin los entrantes silenciados (spec 045, R1.4). Una palabra de baja no
    tiene turno, pero el hilo la enseña marcada (spec 050, 5.3)."""
    return sa.or_(Message.skipped_reason.is_(None), Message.skipped_reason == "opted_out")


def _shown_message() -> sa.ColumnElement[bool]:
    """Los mensajes que el hilo enseña: desde el primero atendido, sin los
    silenciados. Correlacionado con ``Conversation``."""
    return sa.and_(_not_silenced(), Message.created_at >= Conversation.attended_at)


def encode_cursor(at: datetime | None, id_: uuid.UUID) -> str:
    raw = f"{at.isoformat() if at else ''}|{id_}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime | None, uuid.UUID]:
    padded = cursor + "=" * (-len(cursor) % 4)
    at_raw, id_raw = base64.urlsafe_b64decode(padded.encode()).decode().split("|", 1)
    return (datetime.fromisoformat(at_raw) if at_raw else None), uuid.UUID(id_raw)


@dataclass(frozen=True)
class Author:
    kind: str  # contact | agent | member | operator
    name: str | None = None
    is_me: bool = False


@dataclass(frozen=True)
class LastMessage:
    at: datetime
    author: Author
    preview: str
    has_media: bool
    #: Spec 103: el formato del mensaje (``message_view.FORMATS``).
    format: str | None = None


@dataclass(frozen=True)
class ListItem:
    id: uuid.UUID
    contact_name: str
    contact_handle: str
    channel_kind: str
    state: str
    assignee: Author | None
    last_message: LastMessage | None
    unread: bool
    tags: list[str]
    # Spec 030: the agent of the conversation's number — only with 2+ agents.
    # Spec 047 (53.2): who answers now, the target when Recepción handed it over.
    agent: tuple[uuid.UUID, str] | None = None
    # Spec 045 (R3.1): why and since when it waits — only while it waits.
    waiting_reason: str | None = None
    waiting_since: datetime | None = None
    # Spec 047 (53.2): «La atiende {agente}» — only when Recepción handed it over.
    handled_by: tuple[uuid.UUID, str] | None = None
    #: Instagram / Messenger: where the person's profile picture is stored.
    contact_avatar_key: str | None = None


@dataclass
class ListPage:
    items: list[ListItem] = field(default_factory=list)
    next_cursor: str | None = None
    unread: int = 0
    waiting: int = 0
    has_any: bool = False
    channel_kinds: list[str] = field(default_factory=list)
    #: Spec 056 (6.2, D6): cuántas resueltas hay cuando «Abiertas» —la lista por
    #: defecto, sin búsqueda, agente ni canal— sale vacía. Si no, 0.
    resolved: int = 0


@dataclass(frozen=True)
class Members:
    """Las personas del cliente, para decir quién escribió o quién atiende.

    Se buscan por dos llaves que nunca chocan: el ``user_id`` de la consola
    (texto de Better Auth; lo guardan ``assigned_user_id``, ``inbox_reads`` y
    los eventos) y el id de la membresía (UUID; lo guarda
    ``messages.actor_id``, que es una columna UUID)."""

    by_key: dict[str, tuple[str, str]] = field(default_factory=dict)

    def author(self, key: str | None, *, me: str) -> Author:
        name, user_id = self.by_key.get(key or "", (None, None))
        return Author(kind="member", name=name, is_me=user_id is not None and user_id == me)


async def client_agents(session: AsyncSession) -> list[tuple[uuid.UUID, str]]:
    """The client's active agents, principal first (RLS: the session's client)."""
    rows = await session.execute(
        sa.select(Agent.id, Agent.name)
        .where(Agent.status == AgentStatus.ACTIVE.value)
        .order_by(Agent.created_at, Agent.id)
    )
    return [(aid, str(name)) for aid, name in rows.all()]


def agent_of_channel(agents: list[tuple[uuid.UUID, str]]) -> sa.ColumnElement[uuid.UUID | None]:
    """Who answers on a conversation's number: its agent, else the principal."""
    if not agents:
        return Channel.agent_id.expression
    return sa.func.coalesce(
        Channel.agent_id, sa.cast(sa.literal(str(agents[0][0])), PG_UUID(as_uuid=True))
    )


def handled_by_col() -> sa.ScalarSelect[uuid.UUID]:
    """Spec 047 (53.2): the agent Recepción handed the conversation to, while it
    is alive (an archived one gives it back to the number's agent, as the turn
    does: ``services.reception.agent_for_conversation``). Correlated with
    ``Conversation``."""
    return (
        sa.select(Agent.id)
        .where(Agent.id == Conversation.handled_by_agent_id, Agent.lifecycle != "archived")
        .correlate(Conversation)
        .scalar_subquery()
    )


def agent_of_conversation(
    agents: list[tuple[uuid.UUID, str]],
) -> sa.ColumnElement[uuid.UUID | None]:
    """Who answers in a conversation: Recepción's target, else the number's agent."""
    return sa.func.coalesce(handled_by_col(), agent_of_channel(agents))


async def member_names(session: AsyncSession, tenant_id: uuid.UUID) -> Members:
    rows = await session.execute(
        sa.select(
            ClientMembership.id,
            ClientMembership.user_id,
            ClientMembership.display_name,
            ClientMembership.email,
        ).where(ClientMembership.tenant_id == tenant_id)
    )
    by_key: dict[str, tuple[str, str]] = {}
    for membership_id, user_id, name, email in rows.all():
        entry = (str(name or email), str(user_id))
        by_key[str(user_id)] = entry
        by_key[str(membership_id)] = entry
    return Members(by_key)


def author_of(
    direction: MessageDirection,
    actor_kind: str | None,
    actor_id: uuid.UUID | None,
    *,
    me: str,
    names: Members,
) -> Author:
    if direction == MessageDirection.INBOUND:
        return Author(kind="contact")
    if actor_kind == "member":
        return names.author(str(actor_id) if actor_id else None, me=me)
    if actor_kind in {"operator", "owner"}:
        return Author(kind="operator")
    return Author(kind="agent")


def _not_a_change() -> sa.ColumnElement[bool]:
    """Spec 103: la fila de una edición o de un borrado (102, D9) no es el último
    mensaje de la lista: el cambio ya está en su original, y no mueve la Bandeja."""
    return sa.or_(Message.kind.is_(None), Message.kind.not_in(("edit", "delete")))


async def list_conversations(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    me: str,
    flt: Filter,
    q: str | None,
    cursor: str | None,
    limit: int,
    agent: uuid.UUID | None = None,
    channel: ChannelType | None = None,
    locale: str = "es",
) -> ListPage:
    page = ListPage()
    unread = unread_expr(me)
    agents = await client_agents(session)
    # Spec 047 (53.2): who answers now — the filter by agent included.
    agent_col = agent_of_conversation(agents)
    names_by_agent = dict(agents)
    base = (
        sa.select(
            Conversation,
            Customer.name,
            Customer.identifier,
            Channel.type,
            Customer.avatar_s3_key,
            unread.label("unread"),
            agent_col.label("agent_id"),
            handled_by_col().label("handled_by"),
        )
        .join(Customer, Customer.id == Conversation.customer_id)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(_in_inbox())
    )
    if flt == "resolved":
        base = base.where(Conversation.status == ConversationStatus.CLOSED)
    elif flt == "waiting":
        base = base.where(Conversation.status == ConversationStatus.ESCALATED)
    else:
        base = base.where(Conversation.status != ConversationStatus.CLOSED)
        if flt == "unread":
            base = base.where(unread)
    if agent is not None:
        base = base.where(agent_col == agent)
    if channel is not None:
        base = base.where(Channel.type == channel)
    if q:
        like = f"%{q.strip()}%"
        in_messages = (
            sa.select(sa.literal(1))
            .select_from(Message)
            .where(
                Message.conversation_id == Conversation.id,
                _shown_message(),
                Message.content.ilike(like),
            )
            .exists()
        )
        base = base.where(
            sa.or_(Customer.name.ilike(like), Customer.identifier.ilike(like), in_messages)
        )
    if cursor:
        c_at, c_id = decode_cursor(cursor)
        if c_at is not None:
            base = base.where(
                sa.or_(
                    Conversation.last_message_at < c_at,
                    sa.and_(Conversation.last_message_at == c_at, Conversation.id < c_id),
                    Conversation.last_message_at.is_(None),
                )
            )
        else:
            base = base.where(Conversation.last_message_at.is_(None), Conversation.id < c_id)
    stmt = base.order_by(
        Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc()
    ).limit(limit + 1)
    rows = (await session.execute(stmt)).all()
    shown = rows[:limit]
    if len(rows) > limit and shown:
        last = shown[-1][0]
        page.next_cursor = encode_cursor(last.last_message_at, last.id)

    ids = [r[0].id for r in shown]
    names = await member_names(session, tenant_id)
    last_by_conv: dict[uuid.UUID, Message] = {}
    tags_by_conv: dict[uuid.UUID, list[str]] = {}
    waiting_by_conv: dict[uuid.UUID, tuple[str | None, datetime]] = {}
    if ids:
        ranked = (
            sa.select(
                Message,
                sa.func.row_number()
                .over(partition_by=Message.conversation_id, order_by=Message.created_at.desc())
                .label("rn"),
            )
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.conversation_id.in_(ids), _shown_message(), _not_a_change())
            .subquery()
        )
        latest = aliased(Message, ranked)
        for row_msg in (await session.execute(sa.select(latest).where(ranked.c.rn == 1))).scalars():
            last_by_conv[row_msg.conversation_id] = row_msg
        for cid, tag in (
            await session.execute(
                sa.select(ConversationTag.conversation_id, ConversationTag.tag)
                .where(ConversationTag.conversation_id.in_(ids))
                .order_by(ConversationTag.created_at)
            )
        ).all():
            tags_by_conv.setdefault(cid, []).append(str(tag))
        waiting_ids = [r[0].id for r in shown if r[0].status == ConversationStatus.ESCALATED]
        if waiting_ids:
            waiting_by_conv = await _last_escalations(session, waiting_ids)

    show_agents = len(agents) > 1
    for conv, name, identifier, channel_type, avatar_key, is_unread, agent_id, handled_by in shown:
        msg = last_by_conv.get(conv.id)
        seen = view_of(msg, locale) if msg is not None else None
        last = (
            LastMessage(
                at=msg.created_at,
                author=author_of(msg.direction, msg.actor_kind, msg.actor_id, me=me, names=names),
                # Spec 103 (3.1): el resumen de la vista, sin marcas.
                preview=seen.preview,
                has_media=bool(msg.media_s3_key or msg.media_kind),
                format=seen.format,
            )
            if msg is not None and seen is not None
            else None
        )
        assignee = names.author(conv.assigned_user_id, me=me) if conv.assigned_user_id else None
        handle = display_handle(str(identifier), str(getattr(channel_type, "value", channel_type)))
        page.items.append(
            ListItem(
                id=conv.id,
                # Sin nombre, el contacto se llama por su número, también con «+» (13.3).
                contact_name=str(name or handle),
                contact_handle=handle,
                contact_avatar_key=avatar_key,
                channel_kind=str(getattr(channel_type, "value", channel_type)),
                state=state_of(conv),
                assignee=assignee,
                last_message=last,
                unread=bool(is_unread),
                tags=tags_by_conv.get(conv.id, []),
                agent=(
                    (agent_id, names_by_agent.get(agent_id, "—"))
                    if show_agents and agent_id is not None
                    else None
                ),
                waiting_reason=waiting_by_conv.get(conv.id, (None, None))[0],
                waiting_since=waiting_by_conv.get(conv.id, (None, None))[1],
                handled_by=(
                    (handled_by, names_by_agent.get(handled_by, "—"))
                    if handled_by is not None
                    else None
                ),
            )
        )

    counts_base = (
        sa.select(sa.func.count())
        .select_from(Conversation)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(_in_inbox())
    )
    page.unread = int(
        await session.scalar(
            counts_base.where(Conversation.status != ConversationStatus.CLOSED, unread)
        )
        or 0
    )
    page.waiting = int(
        await session.scalar(counts_base.where(Conversation.status == ConversationStatus.ESCALATED))
        or 0
    )
    page.has_any = bool(await session.scalar(counts_base))
    if (
        flt == "all"
        and not q
        and agent is None
        and channel is None
        and not cursor
        and not page.items
        and page.has_any
    ):
        page.resolved = int(
            await session.scalar(
                counts_base.where(Conversation.status == ConversationStatus.CLOSED)
            )
            or 0
        )
    kinds = await session.execute(
        sa.select(sa.distinct(Channel.type)).where(
            _not_playground(), Channel.config["role"].astext.is_distinct_from("notifications")
        )
    )
    page.channel_kinds = sorted(str(getattr(k, "value", k)) for (k,) in kinds.all())
    return page


async def _last_escalations(
    session: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str | None, datetime]]:
    """El motivo y el momento del último escalado de cada conversación."""
    ranked = (
        sa.select(
            ConversationEvent.conversation_id,
            ConversationEvent.payload,
            ConversationEvent.created_at,
            sa.func.row_number()
            .over(
                partition_by=ConversationEvent.conversation_id,
                order_by=ConversationEvent.created_at.desc(),
            )
            .label("rn"),
        )
        .where(
            ConversationEvent.conversation_id.in_(ids),
            ConversationEvent.kind == ConversationEventKind.ESCALATED.value,
        )
        .subquery()
    )
    out: dict[uuid.UUID, tuple[str | None, datetime]] = {}
    for cid, payload, at in (
        await session.execute(
            sa.select(ranked.c.conversation_id, ranked.c.payload, ranked.c.created_at).where(
                ranked.c.rn == 1
            )
        )
    ).all():
        reason = (payload or {}).get("reason") or None
        out[cid] = (str(reason) if reason else None, at)
    return out


async def counts(session: AsyncSession, *, me: str) -> tuple[int, int]:
    unread = unread_expr(me)
    base = (
        sa.select(sa.func.count())
        .select_from(Conversation)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(_in_inbox())
    )
    n_unread = await session.scalar(
        base.where(Conversation.status != ConversationStatus.CLOSED, unread)
    )
    n_waiting = await session.scalar(
        base.where(Conversation.status == ConversationStatus.ESCALATED)
    )
    return int(n_unread or 0), int(n_waiting or 0)


async def first_waiting(session: AsyncSession) -> uuid.UUID | None:
    """La conversación que espera a una persona desde hace más tiempo sin
    respuesta —la que «Atender» abre primero—, entre las que la Bandeja
    enseña. RLS: el tenant de la sesión."""
    found: uuid.UUID | None = await session.scalar(
        sa.select(Conversation.id)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(Conversation.status == ConversationStatus.ESCALATED, _in_inbox())
        .order_by(Conversation.last_inbound_at.desc().nulls_last(), Conversation.id)
        .limit(1)
    )
    return found


async def get_conversation(
    session: AsyncSession, conversation_id: uuid.UUID
) -> Conversation | None:
    """La conversación, si es del cliente de la sesión, no es del Playground y
    el agente la atiende o la atendió (spec 045): lo demás, 404."""
    row = await session.execute(
        sa.select(Conversation)
        .join(Channel, Channel.id == Conversation.channel_id)
        .where(Conversation.id == conversation_id, _in_inbox())
    )
    return row.scalar_one_or_none()


@dataclass(frozen=True)
class Activity:
    kind: str
    at: datetime
    actor: Author
    detail: str | None


@dataclass(frozen=True)
class ReplyWindows:
    """Hasta cuándo se puede responder a un contacto (spec 049, requisito 7.3).

    ``open`` y ``closes_at`` son los de una persona; ``agent_open``, los del
    agente. Solo difieren en Instagram y Messenger con Human Agent aprobado:
    la persona tiene 7 días y el agente 24 horas."""

    open: bool
    closes_at: datetime | None
    agent_open: bool


def reply_windows(
    channel_type: str | None,
    last_inbound_at: datetime | None,
    *,
    now: datetime,
    human_agent_approved: bool,
) -> ReplyWindows:
    if last_inbound_at is None:
        return ReplyWindows(open=False, closes_at=None, agent_open=False)
    person = (
        person_window(channel_type, human_agent_approved=human_agent_approved)
        if channel_type is not None
        else WINDOW
    )
    closes = last_inbound_at + person
    return ReplyWindows(
        open=closes > now,
        closes_at=closes,
        agent_open=last_inbound_at + AGENT_WINDOW > now,
    )


@dataclass
class Detail:
    conversation: Conversation
    state: str
    assignee: Author | None
    window_open: bool
    window_closes_at: datetime | None
    channel_kind: str
    channel_connected: bool
    contact_name: str
    contact_handle: str
    first_message_at: datetime | None
    conversations: int
    summary: str | None
    waiting_reason: str | None
    waiting_since: datetime | None
    tags: list[str]
    note_body: str
    note_updated_at: datetime | None
    activity: list[Activity]
    agent: tuple[uuid.UUID, str] | None = None
    # Spec 047 (53.2): «La atiende {agente}» — only when Recepción handed it over.
    handled_by: tuple[uuid.UUID, str] | None = None
    #: Instagram / Messenger: where the person's profile picture is stored.
    contact_avatar_key: str | None = None
    #: Spec 082 (5.4): the WhatsApp username, shown as «@usuario».
    contact_username: str | None = None
    # Spec 049, 7.3: el agente aún puede responder (24 h). En WhatsApp coincide
    # con ``window_open``; en Instagram y Messenger con Human Agent, no.
    agent_window_open: bool = False


def _event_detail(event: ConversationEvent) -> str | None:
    """Lo que la Bandeja dice de un evento: el motivo de un escalado y, de una
    derivación de Recepción (spec 047, 53.2), a quién pasó."""
    if event.kind == "escalated" and event.payload.get("reason"):
        return str(event.payload.get("reason"))
    if event.kind == "agent_changed" and event.payload.get("to_agent_name"):
        return str(event.payload.get("to_agent_name"))
    # Spec 064 (5.2): a conversation the system closed says why («inactivity»).
    if event.kind == "resolved" and event.payload.get("reason"):
        return str(event.payload.get("reason"))
    return None


def _event_actor(actor: str, *, me: str, names: Members) -> Author:
    if actor.startswith("client:"):
        return names.author(actor.removeprefix("client:"), me=me)
    if actor == "contact":
        return Author(kind="contact")
    if actor.startswith("operator:") or actor.startswith("admin:"):
        return Author(kind="operator")
    if actor == "agent":
        return Author(kind="agent")
    return Author(kind="system")


async def detail(
    session: AsyncSession, conversation: Conversation, *, tenant_id: uuid.UUID, me: str
) -> Detail:
    names = await member_names(session, tenant_id)
    customer = await session.get(Customer, conversation.customer_id)
    channel = await session.get(Channel, conversation.channel_id)
    first = await session.scalar(
        sa.select(sa.func.min(Message.created_at))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.customer_id == conversation.customer_id, _shown_message())
    )
    rows_for_customer = int(
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(Conversation)
            .where(
                Conversation.customer_id == conversation.customer_id,
                Conversation.attended_at.is_not(None),
            )
        )
        or 0
    )
    reopened = int(
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(ConversationEvent)
            .where(
                ConversationEvent.conversation_id.in_(
                    sa.select(Conversation.id).where(
                        Conversation.customer_id == conversation.customer_id
                    )
                ),
                ConversationEvent.kind == ConversationEventKind.REOPENED.value,
                ConversationEvent.actor == "contact",
            )
        )
        or 0
    )
    events = (
        (
            await session.execute(
                sa.select(ConversationEvent)
                .where(ConversationEvent.conversation_id == conversation.id)
                .order_by(ConversationEvent.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    last_escalation = next(
        (e for e in events if e.kind == ConversationEventKind.ESCALATED.value), None
    )
    # Spec 082 (R4.1 a R4.4): the agent's summary belongs to an escalation that is
    # still the conversation's — not resolved since, and not from before the
    # conversation started again (``context_from``). A date comparison, no model.
    summary_from = last_escalation
    if summary_from is not None:
        resolved_after = any(
            e.kind == ConversationEventKind.RESOLVED.value
            and e.created_at > summary_from.created_at
            for e in events
        )
        stale = (
            conversation.context_from is not None
            and summary_from.created_at < conversation.context_from
        )
        if resolved_after or stale:
            summary_from = None
    tags = [
        str(t)
        for t in (
            await session.execute(
                sa.select(ConversationTag.tag)
                .where(ConversationTag.conversation_id == conversation.id)
                .order_by(ConversationTag.created_at)
            )
        ).scalars()
    ]
    note = await session.get(ContactNote, conversation.customer_id)
    agents = await client_agents(session)
    agent: tuple[uuid.UUID, str] | None = None
    # Spec 047 (53.2): Recepción la derivó — la atiende el destino mientras viva.
    handled_id = await session.scalar(
        sa.select(Agent.id).where(
            Agent.id == conversation.handled_by_agent_id, Agent.lifecycle != "archived"
        )
    )
    handled_by = (handled_id, dict(agents).get(handled_id, "—")) if handled_id else None
    if len(agents) > 1:
        agent_id = handled_id or (channel.agent_id if channel else None) or agents[0][0]
        agent = (agent_id, dict(agents).get(agent_id, "—"))
    # Spec 049: on Instagram and Messenger, once Meta approves HUMAN_AGENT, a
    # person can still answer for 7 days; the composer stays open that long,
    # and says the agent no longer can after 24 hours (requisito 7.3).
    windows = reply_windows(
        channel.type.value if channel is not None else None,
        conversation.last_inbound_at,
        now=datetime.now(UTC),
        human_agent_approved=get_settings().meta_human_agent_approved,
    )
    payload: dict[str, Any] = last_escalation.payload if last_escalation is not None else {}
    # Sin nombre, el contacto se llama por su número, también con «+» (13.3).
    handle = display_handle(
        customer.identifier if customer else "",
        str(getattr(channel.type, "value", channel.type)) if channel else None,
    )
    return Detail(
        conversation=conversation,
        state=state_of(conversation),
        assignee=(
            names.author(conversation.assigned_user_id, me=me)
            if conversation.assigned_user_id
            else None
        ),
        window_open=windows.open,
        window_closes_at=windows.closes_at,
        agent_window_open=windows.agent_open,
        channel_kind=str(getattr(channel.type, "value", channel.type)) if channel else "whatsapp",
        channel_connected=bool(channel and channel.status == ChannelStatus.ACTIVE),
        contact_name=str((customer.name or handle) if customer else "—"),
        contact_handle=handle,
        contact_avatar_key=customer.avatar_s3_key if customer else None,
        contact_username=(customer.username or None) if customer else None,
        first_message_at=first,
        conversations=rows_for_customer + reopened,
        summary=(summary_from.payload.get("customer_summary") or None) if summary_from else None,
        waiting_reason=(payload.get("reason") or None)
        if (last_escalation and conversation.status == ConversationStatus.ESCALATED)
        else None,
        waiting_since=last_escalation.created_at
        if (last_escalation and conversation.status == ConversationStatus.ESCALATED)
        else None,
        tags=tags,
        note_body=note.body if note else "",
        note_updated_at=note.updated_at if note else None,
        activity=[
            Activity(
                kind=e.kind,
                at=e.created_at,
                actor=_event_actor(e.actor, me=me, names=names),
                detail=(_event_detail(e) or "")[:80] or None,
            )
            for e in events
        ],
        agent=agent,
        handled_by=handled_by,
    )


@dataclass(frozen=True)
class Quote:
    """Spec 103 (D4): el mensaje citado, de la misma conversación. ``missing``
    si no está guardado (o no es de aquí); ``deleted`` si se borró, sin su texto."""

    text: str | None = None
    author: Author | None = None
    missing: bool = False
    deleted: bool = False


@dataclass(frozen=True)
class Reaction:
    """Spec 103 (D3): la última reacción de un autor a un mensaje."""

    emoji: str
    author: Author


@dataclass(frozen=True)
class ThreadItem:
    type: str  # message | event
    id: uuid.UUID
    at: datetime
    direction: str | None = None
    author: Author | None = None
    text: str | None = None
    media_kind: str | None = None
    media_filename: str | None = None
    media_transcript: str | None = None
    delivery: str | None = None
    failure_reason: str | None = None
    event_kind: str | None = None
    detail: str | None = None
    unsent: bool = False
    comment: bool = False
    opted_out: bool = False
    # Spec 103: cada mensaje como lo que es (``message_view``).
    format: str | None = None
    details: dict[str, Any] | None = None
    quote: Quote | None = None
    reactions: tuple[Reaction, ...] = ()
    no_reply_reason: str | None = None
    edited: bool = False
    deleted: bool = False
    media_mime: str | None = None
    media_size_bytes: int | None = None
    media_stored: bool = False


async def thread(
    session: AsyncSession,
    conversation: Conversation,
    *,
    tenant_id: uuid.UUID,
    me: str,
    before: str | None,
    limit: int,
    locale: str = "es",
) -> tuple[list[ThreadItem], str | None]:
    """Mensajes y eventos en orden, paginando hacia atrás desde ``before``."""
    names = await member_names(session, tenant_id)
    # Spec 045 (R1.4): desde el primer mensaje atendido, sin los silenciados.
    shown = sa.select(Message).where(Message.conversation_id == conversation.id, _not_silenced())
    if conversation.attended_at is not None:
        shown = shown.where(Message.created_at >= conversation.attended_at)
    msg_stmt = shown
    ev_stmt = sa.select(ConversationEvent).where(
        ConversationEvent.conversation_id == conversation.id
    )
    if conversation.attended_at is not None:
        # «Vaciar» (2026-11-01) moves this floor: what happened before goes with it.
        ev_stmt = ev_stmt.where(ConversationEvent.created_at >= conversation.attended_at)
    if before:
        b_at, _ = decode_cursor(before)
        if b_at is not None:
            msg_stmt = msg_stmt.where(Message.created_at < b_at)
            ev_stmt = ev_stmt.where(ConversationEvent.created_at < b_at)
    msgs = (
        (await session.execute(msg_stmt.order_by(Message.created_at.desc()).limit(limit + 1)))
        .scalars()
        .all()
    )
    evs = (
        (
            await session.execute(
                ev_stmt.order_by(ConversationEvent.created_at.desc()).limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    quoted = await _quoted(session, shown, msgs)
    reactions = await _reactions(session, shown, msgs, me=me, names=names)
    items: list[ThreadItem] = []
    for m in msgs:
        status = str(getattr(m.status, "value", m.status)) if m.status is not None else None
        seen = view_of(m, locale)
        items.append(
            ThreadItem(
                type="message",
                id=m.id,
                at=m.created_at,
                direction=str(getattr(m.direction, "value", m.direction)),
                author=author_of(m.direction, m.actor_kind, m.actor_id, me=me, names=names),
                # Spec 103 (5.2): un texto legible, sin marcas, también para las
                # apps ya instaladas. Vacío cuando el archivo se enseña solo, y
                # en un borrado: cada cliente dice el suyo con ``unsent``.
                text=None if seen.deleted else (seen.readable or None),
                media_kind=m.media_kind
                or (LOST_STORY_MEDIA_KIND if _lost_story(m, seen) else None),
                media_filename=m.media_filename,
                media_transcript=m.media_transcript,
                delivery=status if m.direction == MessageDirection.OUTBOUND else None,
                failure_reason=(m.last_error or m.failure_code) if status == "failed" else None,
                # Spec 102 (2.7): ``deleted_at`` o la marca de antes.
                unsent=seen.deleted,
                opted_out=m.skipped_reason == "opted_out",
                comment=m.direction == MessageDirection.INBOUND
                and (m.provider_message_id or "").startswith("comment:"),
                format=seen.format,
                details=seen.details,
                quote=_quote_of(m, quoted, locale=locale, me=me, names=names),
                reactions=reactions.get(m.provider_message_id or "", ()),
                no_reply_reason=(
                    m.no_reply_reason if m.no_reply_reason in NO_REPLY_REASONS else None
                ),
                edited=m.edited_at is not None and not seen.deleted,
                deleted=seen.deleted,
                media_mime=m.media_mime,
                media_size_bytes=m.media_size_bytes,
                media_stored=bool(m.media_s3_key),
            )
        )
    for e in evs:
        items.append(
            ThreadItem(
                type="event",
                id=e.id,
                at=e.created_at,
                author=_event_actor(e.actor, me=me, names=names),
                event_kind=e.kind,
                detail=_event_detail(e),
            )
        )
    items.sort(key=lambda i: i.at, reverse=True)
    more = len(items) > limit
    page = items[:limit]
    page.reverse()
    next_before = encode_cursor(page[0].at, page[0].id) if (more and page) else None
    return page, next_before


#: Spec 103 (6.1, D8): el ``media.kind`` de una historia cuya copia no se guardó.
#: Sin archivo no se sabe si era una foto o un vídeo, y ``document`` es lo que ya
#: queda de un mime desconocido (el worker, ``_story_media_kind``). Es además el
#: único de los cuatro que la app 1.3.1 pinta sin pedir nada al abrir el hilo, y
#: uno nuevo le daría «undefined» (5.2). La consola y la 1.4.0 no deciden por este
#: ``kind`` sino por ``format="story"`` con ``stored=false``.
LOST_STORY_MEDIA_KIND = "document"


def _lost_story(m: Message, seen: MessageView) -> bool:
    """Spec 103 (6.1, D8): una historia que traía una foto o un vídeo y se quedó
    sin copia (la descarga falló, no cabía, o es de antes de la 103).

    Sin migración: la marca duradera es ``details.url``, que la 102 guarda siempre.
    Hubo archivo si esa URL cumple la regla con la que el adaptador ofrece la copia
    (``meta_social/webhook_adapter.py``, ``_story_media``): ``https``, sin usuario
    y de un host de Meta. Otra URL nunca se intentó, y un borrado o la retención
    vacían ``details``."""
    if seen.deleted or seen.format != "story" or m.direction != MessageDirection.INBOUND:
        return False
    if m.media_s3_key or m.media_kind:
        return False
    details = m.details if isinstance(m.details, Mapping) else None
    url = details.get("url") if details else None
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https" and not parts.username and host.endswith(ATTACHMENT_HOST_SUFFIXES)
    )


#: El aviso de que un turno nace de un comentario (spec 049): el id va en
#: ``context_message_id`` para la respuesta privada, y no es una cita.
_COMMENT_CONTEXT = "comment:"


async def _quoted(
    session: AsyncSession, shown: sa.Select[tuple[Message]], msgs: Sequence[Message]
) -> dict[str, Message]:
    """Spec 103 (D4): los mensajes citados, **solo de esta conversación** y de lo
    que el hilo enseña (``shown``): sin lo silenciado y sin lo que «Vaciar» dejó
    atrás. El id de la plataforma no es único en la base: manda el primero."""
    cited = {
        m.context_message_id
        for m in msgs
        if m.context_message_id and not m.context_message_id.startswith(_COMMENT_CONTEXT)
    }
    if not cited:
        return {}
    rows = await session.execute(
        shown.where(Message.provider_message_id.in_(cited)).order_by(Message.created_at, Message.id)
    )
    found: dict[str, Message] = {}
    for row in rows.scalars():
        found.setdefault(str(row.provider_message_id), row)
    return found


def _quote_of(
    m: Message, quoted: dict[str, Message], *, locale: str, me: str, names: Members
) -> Quote | None:
    ref = m.context_message_id
    if not ref or ref.startswith(_COMMENT_CONTEXT):
        return None
    target = quoted.get(ref)
    if target is None or target.id == m.id:
        return Quote(missing=True)
    seen = view_of(target, locale)
    if seen.deleted:
        return Quote(deleted=True)
    return Quote(
        text=seen.preview,
        author=author_of(target.direction, target.actor_kind, target.actor_id, me=me, names=names),
    )


async def _reactions(
    session: AsyncSession,
    shown: sa.Select[tuple[Message]],
    msgs: Sequence[Message],
    *,
    me: str,
    names: Members,
) -> dict[str, tuple[Reaction, ...]]:
    """Spec 103 (D3): las reacciones de cada mensaje, buscadas en toda la
    conversación (la reacción puede caer en otra página que su mensaje) y solo
    en ella. La última de cada autor manda; una quitada no sale."""
    targets = {m.provider_message_id for m in msgs if m.provider_message_id}
    if not targets:
        return {}
    rows = await session.execute(
        shown.where(Message.reaction_target_wamid.in_(targets)).order_by(
            Message.created_at, Message.id
        )
    )
    latest: dict[str, dict[tuple[str, str, str], tuple[str | None, Message]]] = {}
    for row in rows.scalars():
        who = (
            str(getattr(row.direction, "value", row.direction)),
            row.actor_kind or "",
            str(row.actor_id or ""),
        )
        latest.setdefault(str(row.reaction_target_wamid), {})[who] = (
            reaction_emoji(MessageFacts.of(row)),
            row,
        )
    out: dict[str, tuple[Reaction, ...]] = {}
    for target, by_author in latest.items():
        out[target] = tuple(
            Reaction(
                emoji=emoji,
                author=author_of(row.direction, row.actor_kind, row.actor_id, me=me, names=names),
            )
            for emoji, row in by_author.values()
            if emoji
        )
    return out


__all__ = [
    "WINDOW",
    "Author",
    "Detail",
    "ListPage",
    "Members",
    "Quote",
    "Reaction",
    "ThreadItem",
    "counts",
    "detail",
    "display_handle",
    "first_waiting",
    "get_conversation",
    "list_conversations",
    "state_of",
    "thread",
]
