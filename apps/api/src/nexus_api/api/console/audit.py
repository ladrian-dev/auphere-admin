"""``/console/audit`` — the partner's audit trail (CP-28 backend).

Rows from ``audit_log`` that belong to the partner: every row of any of
its clients (``tenant_id IN partner_tenants``) plus the platform-level
rows the console itself writes about the partner (team, keys, alerts —
written with ``tenant_id NULL`` and ``target = partner:<id>``). Nothing
else can match: the filter is built from the principal, not from input.

Each row is rendered into a one-line human summary in the requested
language (``?lang=es|en``) from ``console_audit_vocabulary`` (migration
0084) — cached in-process for :data:`VOCAB_TTL_S`; an action without
vocabulary falls back to "{actor} · {action} · {target}". The raw payloads
(``before``/``after``) stay inside.

``audit_log`` is RLS-forced per tenant, so the cross-client read runs
under the reporting role (``services/console_reporting.py``); the tenant
filter is the boundary. ``GET /audit/export.csv`` streams the same query.
"""

from __future__ import annotations

import base64
import csv
import io
import re
import time
import uuid
from collections.abc import AsyncIterator, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.api.deps import get_db_session
from nexus_api.core.console_auth import ConsolePrincipal, require_console_principal
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import AuditLog, Connector, PartnerMembership, PartnerTenant
from nexus_api.db.models.client_access import ClientMembership
from nexus_api.services.business.clock import BusinessClock, load_clock
from nexus_api.services.console_reporting import csv_safe, partner_mappings, reporting_transaction

from . import audit_words
from .schemas import AuditEntryOut, AuditPageOut
from .schemas_home_usage import (
    AuditFilterOptionOut,
    AuditFiltersOut,
    AuditVocabularyEntryOut,
    AuditVocabularyOut,
)

router = APIRouter(prefix="/audit")

VOCAB_TTL_S = 300.0
_LANGS = ("es", "en")

#: Spec 017 (R11.5): every category of ``console_audit_vocabulary`` has a
#: business name in both languages, so the console can offer «filtrar por
#: categoría». A category seeded without a label fails
#: ``test_console_audit_vocab_017``.
CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "admin": {"es": "Operador", "en": "Operator"},
    "agents": {"es": "Agentes", "en": "Agents"},
    "auth": {"es": "Acceso", "en": "Access"},
    "billing": {"es": "Facturación", "en": "Billing"},
    # Spec 047 (events.md §4): la ficha, las integraciones, el constructor y la mejora.
    "builder": {"es": "Constructor", "en": "Builder"},
    "business": {"es": "Negocio", "en": "Business"},
    "improvement": {"es": "Mejora", "en": "Improvement"},
    "integrations": {"es": "Conectores", "en": "Connectors"},
    "channels": {"es": "Canales", "en": "Channels"},
    "clients": {"es": "Clientes", "en": "Clients"},
    "critical": {"es": "Incidencias", "en": "Incidents"},
    "info": {"es": "Actividad", "en": "Activity"},
    "keys": {"es": "Claves de API", "en": "API keys"},
    "knowledge": {"es": "Conocimiento", "en": "Knowledge"},
    "notifications": {"es": "Notificaciones", "en": "Notifications"},
    "support": {"es": "Soporte", "en": "Support"},
    "team": {"es": "Equipo", "en": "Team"},
    "teammates": {"es": "Teammates", "en": "Teammates"},
    "usage": {"es": "Consumo", "en": "Usage"},
    "warning": {"es": "Avisos", "en": "Warnings"},
    "workstation": {"es": "Máquinas", "en": "Machines"},
}


@dataclass(frozen=True)
class VocabEntry:
    action: str
    category: str
    severity: str
    summary_es: str
    summary_en: str

    def summary(self, lang: str) -> str:
        return self.summary_es if lang == "es" else self.summary_en


_vocab_cache: dict[str, VocabEntry] | None = None
_vocab_at: float = 0.0


async def load_vocabulary(session: AsyncSession, *, force: bool = False) -> dict[str, VocabEntry]:
    """``console_audit_vocabulary`` → in-process cache (per replica)."""
    global _vocab_cache, _vocab_at
    now = time.monotonic()
    if not force and _vocab_cache is not None and now - _vocab_at < VOCAB_TTL_S:
        return _vocab_cache
    async with session.begin():
        rows = (
            await session.execute(
                sa.text(
                    "SELECT action, category, severity, summary_es, summary_en "
                    "FROM console_audit_vocabulary"
                )
            )
        ).all()
    _vocab_cache = {
        r[0]: VocabEntry(
            action=r[0], category=r[1], severity=r[2], summary_es=r[3], summary_en=r[4]
        )
        for r in rows
    }
    _vocab_at = time.monotonic()
    return _vocab_cache


def reset_vocabulary_cache_for_tests() -> None:
    global _vocab_cache, _vocab_at
    _vocab_cache = None
    _vocab_at = 0.0


def _encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{row_id}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        ts, rid = raw.split("|", 1)
        return datetime.fromisoformat(ts), uuid.UUID(rid)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid cursor"
        ) from None


COMPANION_ACTOR = "Companion"

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


async def partner_member_emails(session: AsyncSession, partner_id: uuid.UUID) -> dict[str, str]:
    """``user_id`` → correo, **solo del partner del llamante** (cabo 3).

    Una consulta por petición, no una por fila: el equipo de un partner es
    pequeño y acotado, así que traerlo entero es más barato que resolver
    uno a uno y evita el N+1 en la exportación en flujo.

    Por qué por membresía y no por ``companion.actions.decided_by``, que es
    lo que decía §12 de ``CONTRACT-V2.md``: esa tabla tiene **RLS por
    principal**, así que una consulta desde la sesión de quien mira la
    auditoría solo vería sus PROPIAS acciones — y la escritura que hizo el
    Companion de un compañero se seguiría pintando *Companion* a secas, que
    es justo lo que el cabo pide arreglar. Resolver contra
    ``partner_memberships`` cumple la intención y la restricción: por
    construcción no puede devolver el correo de otro partner.
    """
    # Transacción propia y corta, como ``partner_mappings`` y
    # ``load_vocabulary``: sin ella la sesión queda con una transacción
    # implícita abierta y ``reporting_transaction`` no puede abrir la suya.
    async with session.begin():
        rows = (
            await session.execute(
                sa.select(PartnerMembership.user_id, PartnerMembership.email).where(
                    PartnerMembership.partner_id == partner_id
                )
            )
        ).all()
    return {str(user_id): str(email) for user_id, email in rows if email}


ActorScope = Literal["partner", "client"]


@dataclass(frozen=True)
class AuditPeople:
    """Spec 073 (1.3, 1.4): quién es quién en la Auditoría de **un** partner.

    ``emails``: ``user_id`` → correo de su equipo (lo de siempre). ``names``:
    correo (en minúsculas) → nombre, de su equipo y de las personas de **sus**
    clientes. Se lee por ``partner_id`` explícito: por construcción no puede
    traer a nadie de otro partner (garantía 1), aunque un correo coincida.
    """

    emails: dict[str, str]
    names: dict[str, str]


async def audit_people(session: AsyncSession, partner_id: uuid.UUID) -> AuditPeople:
    async with session.begin():
        team = (
            await session.execute(
                sa.select(
                    PartnerMembership.user_id,
                    PartnerMembership.email,
                    PartnerMembership.display_name,
                ).where(PartnerMembership.partner_id == partner_id)
            )
        ).all()
        clients = (
            await session.execute(
                sa.select(ClientMembership.email, ClientMembership.display_name).where(
                    ClientMembership.partner_id == partner_id
                )
            )
        ).all()
    names: dict[str, str] = {}
    for email, name in clients:
        if email and name and name.strip():
            names[str(email).lower()] = name.strip()
    # El equipo del partner manda si un correo estuviera en los dos sitios.
    for _uid, email, name in team:
        if email and name and name.strip():
            names[str(email).lower()] = name.strip()
    return AuditPeople(
        emails={str(uid): str(email) for uid, email, _n in team if email},
        names=names,
    )


def actor_scope(actor: str) -> ActorScope | None:
    """Spec 073 (1.3): del equipo del partner o de un cliente; ``None`` si no es una persona."""
    if actor.startswith(("console:", "companion:")):
        return "partner"
    if actor.startswith("client:"):
        return "client"
    return None


def actor_display(actor: str, people: AuditPeople) -> str:
    """Spec 073 (1.4): una persona, un nombre. El nombre si se conoce; si no, el
    correo, como hasta ahora. Lo que no es una persona se dice como siempre."""
    human = _human_actor(actor, people.emails)
    if actor.startswith(("console:", "client:")):
        return people.names.get(human.lower(), human)
    if actor.startswith("companion:") and " · " in human:
        companion, email = human.split(" · ", 1)
        return f"{companion} · {people.names.get(email.lower(), email)}"
    return human


#: Spec 073 (1.6, D3): los accesos (entrar, salir, cerrar la sesión). «Solo cambios»
#: los deja fuera. Renovar la sesión y los intentos fallidos no se escriben en la
#: Auditoría; si un día se escriben, van aquí. ``client_phone.revoked`` (quitar un
#: teléfono) y ``client_account.deletion_requested`` son cambios, aunque su
#: categoría sea ``auth``: por eso es una lista de acciones y no una categoría.
ACCESS_ACTIONS: tuple[str, ...] = (
    "console.auth.login",
    "console.auth.logout",
    "client_phone.signed_in",
    "client_phone.signed_out",
    "client_phone.closed",
)

AuditView = Literal["changes", "all"]


#: El valor del filtro «Auphere» de la Auditoría.
AUPHERE_FILTER = "admin:"


def _human_actor(actor: str, emails: dict[str, str] | None = None) -> str:
    # ``console:maria@x.com`` → ``maria@x.com``; ``admin:1a2b3c4d`` → ``Auphere``.
    if actor.startswith("console:"):
        # ``team.py`` writes ``console:<user_id>`` instead of the email.
        who = actor.removeprefix("console:")
        return (emails or {}).get(who, who) if _UUID_RE.match(who) else who
    if actor.startswith("companion:"):
        # El Companion escribe como ``companion:<user_id>`` (CONTRACT-V1 §10.1):
        # el identificador, y no el correo, porque quien lo fija es el ejecutor
        # de herramientas y ahí no hay membresía cargada.
        #
        # Aquí sí la hay, así que se resuelve (cabo 3 de la Ola 2): "Companion
        # · maria@facelad.com" dice qué pasó Y quién lo autorizó, que son dos
        # datos distintos y los dos hacen falta. Sin resolución posible —un
        # miembro que ya no está— cae a *Companion* a secas, **nunca al uuid
        # crudo**: un identificador en una página de auditoría no le dice nada
        # a nadie y solo ensucia la línea.
        user_id = actor.removeprefix("companion:")
        email = (emails or {}).get(user_id)
        return f"{COMPANION_ACTOR} · {email}" if email else COMPANION_ACTOR
    if actor.startswith("client:"):
        # Spec 030 (R16.1): la persona de un cliente, por su correo. El partner
        # ve quién de su cliente hizo qué, nunca el contenido.
        return actor.removeprefix("client:")
    if actor.startswith(("admin:", "operator:")):
        # ``operator:<correo>`` es el equipo de Auphere desde el admin (spec 030):
        # al partner le dice «Auphere», no el correo de un empleado.
        return "Auphere"
    if actor.startswith("partner:"):
        return "API key"
    if actor.startswith("reviewer:"):
        # Who approved a payment from WhatsApp: their number is who they are.
        return actor.removeprefix("reviewer:")
    # Spec 029: everything else is Auphere working on its own — a cron, a
    # webhook, the agent (``system:connector_reconcile_cron``,
    # ``budget_gate``, ``tiktok:oauth_callback``, ``device:<id>``…). Its
    # internal name says nothing to a partner, and an actor that matches no
    # known form must never be shown raw: one writer stored the admin
    # secret there.
    return "Auphere"


def _moved_amount(after: dict[str, Any], lang: str, before: dict[str, Any] | None = None) -> str:
    from nexus_api.billing.pricing import credits_to_cents, format_usd

    if isinstance(after.get("amount_cents"), int):
        return format_usd(after["amount_cents"], lang)
    if isinstance(after.get("qty"), int):
        return format_usd(credits_to_cents(after["qty"]), lang)
    # ``wallet.admin_purchased`` keeps the balance before and after, in credits.
    prev = (before or {}).get("available")
    if (
        isinstance(after.get("available"), int)
        and isinstance(prev, int)
        and after["available"] > prev
    ):
        return format_usd(credits_to_cents(after["available"] - prev, nearest=True), lang)
    return "?"


def summarise(
    row: AuditLog,
    client_name: str | None,
    vocab: dict[str, VocabEntry],
    lang: str = "en",
    emails: dict[str, str] | None = None,
    *,
    names_by_ref: Mapping[str, str] | None = None,
    connector_names: Mapping[str, str] | None = None,
    partner_name: str | None = None,
    actor_label: str | None = None,
    clock: BusinessClock | None = None,
) -> str:
    """``clock`` is the row's business's (spec 091): a booking hour is said in its
    zone and format. Without it (the operator panel, which mixes businesses), as
    stored."""
    after = row.after_json or {}
    before = row.before_json or {}
    # Spec 029: every placeholder of the vocabulary is filled in
    # ``audit_words``, in words, never with a code or «?». ``actor_label`` is the
    # operator panel's: it names the person where the console says «Auphere».
    values = audit_words.values(
        after=after,
        before=before,
        actor=actor_label or _human_actor(row.actor, emails),
        client_name=client_name,
        lang=lang,
        names_by_ref=names_by_ref or {},
        connector_names=connector_names or {},
        partner_name=partner_name,
        amount=_moved_amount(after, lang, before),
        target=row.target or "",
        clock=clock,
    )
    entry = vocab.get(row.action)
    if entry is None:
        target = row.target or ""
        if _UUID_RE.search(target):
            target = str(values["client"])
        return f"{values['actor']} · {row.action} · {target}"
    # «… 3:00 p. m.» al final de la frase: el punto de la abreviatura la cierra.
    return _MARK_THEN_DOT.sub(r"\1", entry.summary(lang).format_map(values))


#: «p. m.» o «a. m.» seguido del punto de la frase (spec 091).
_MARK_THEN_DOT = re.compile(r"([ap]\. m\.)\.")


def _says_an_hour(row: AuditLog) -> bool:
    """Only ``{when}`` says an hour, and it is read from ``after.starts_at``."""
    return bool((row.after_json or {}).get("starts_at"))


def _hour_tenants(rows: Iterable[AuditLog], mine: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """The businesses of the rows that say an hour, among the partner's own."""
    return {
        r.tenant_id
        for r in rows
        if r.tenant_id is not None and r.tenant_id in mine and _says_an_hour(r)
    }


async def _clocks(tenant_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, BusinessClock]:
    """Spec 091: each business's clock, to say its hours in its zone and format.

    ``business_profiles`` is RLS FORCE and the reporting role does not read it:
    each business is read with its client set (``tenant_scoped_session``), in a
    session of its own, as ``tenants._partner_niches`` does. The ids come from
    rows already filtered by the principal's mappings, never from the request.
    Only the rows that say an hour need one, so most pages read none."""
    out: dict[uuid.UUID, BusinessClock] = {}
    sm = get_sessionmaker()
    for tenant_id in tenant_ids:
        async with sm() as session, tenant_scoped_session(session, tenant_id):
            out[tenant_id] = await load_clock(session)
    return out


ActorKind = Literal["person", "companion", "auphere", "api_key", "machine", "system"]
_ACTOR_KINDS: tuple[tuple[str, ActorKind], ...] = (
    ("console:", "person"),
    ("client:", "person"),
    ("reviewer:", "person"),
    ("operator:", "auphere"),
    ("companion:", "companion"),
    ("admin:", "auphere"),
    ("partner:", "api_key"),
    ("device:", "machine"),
)


Origin = Literal["console", "lite_web", "app", "admin", "api", "system"]
_ORIGINS: frozenset[str] = frozenset({"console", "lite_web", "app", "admin", "api", "system"})


def origin_of(row: AuditLog) -> Origin:
    """Spec 047 (events.md §4): desde dónde se hizo. Lo que la fila dice
    (``after_json.origin``) manda; si no lo dice, se deduce de quién la escribió."""
    said = (row.after_json or {}).get("origin")
    if isinstance(said, str) and said in _ORIGINS:
        return said  # type: ignore[return-value]
    # Spec 073 (1.5): el teléfono del cliente es la app, también en las filas
    # escritas antes de que lo dijeran.
    if row.action.startswith("client_phone.") and row.actor.startswith("client:"):
        return "app"
    kind = actor_kind(row.actor)
    if row.actor.startswith("client:"):
        return "lite_web"
    if kind == "person":
        return "console"
    if kind == "auphere":
        return "admin"
    if kind == "api_key":
        return "api"
    return "system"


def group_similar(
    items: list[AuditEntryOut], keys: list[tuple[str, str, str, str]]
) -> list[AuditEntryOut]:
    """«{n} más como esta» (49.1): las filas seguidas con la misma persona,
    acción, cliente y día se juntan en la primera."""
    out: list[AuditEntryOut] = []
    last: tuple[str, str, str, str] | None = None
    for item, key in zip(items, keys, strict=True):
        if out and key == last:
            out[-1].more_like_this += 1
            continue
        out.append(item)
        last = key
    return out


def actor_kind(actor: str) -> ActorKind:
    """Who wrote the row, so the console can draw a face or an icon."""
    for prefix, kind in _ACTOR_KINDS:
        if actor.startswith(prefix):
            return kind
    return "system"


async def connector_display_names(session: AsyncSession) -> dict[str, str]:
    """``connectors.slug`` → its name («woocommerce» → «WooCommerce»). A
    platform table, small and without RLS: one read per request."""
    async with session.begin():
        rows = (await session.execute(sa.select(Connector.slug, Connector.display_name))).all()
    return {str(slug): str(name) for slug, name in rows if name}


def _scope_filter(
    partner_id: uuid.UUID, mappings: list[PartnerTenant], client: str | None
) -> sa.ColumnElement[bool]:
    """El ámbito de la consulta. Un ``client`` que no sea del partner da 404.

    Antes devolvía la lista vacía con un 200, y para la interfaz daba igual
    —el cliente se elige de una lista, así que el ref siempre existe—; para
    el Companion no, porque el modelo SÍ puede inventarse una referencia, y
    una lista vacía con 200 le deja decir "ese cliente no tiene actividad"
    sobre algo que no existe. Eso es una afirmación falsa **con respaldo**,
    así que R1 no la marca: es peor que una alucinación, porque parece
    verificada. Es exactamente el mismo razonamiento —y el mismo arreglo—
    que en ``usage.py:_scope``.

    Sigue siendo opaco: el ref de otro partner y el inexistente dan el
    **mismo** 404, porque ninguno de los dos está en ``mappings``.
    """
    tenant_ids = [m.tenant_id for m in mappings]
    if client is not None:
        chosen = [m.tenant_id for m in mappings if m.external_client_ref == client]
        if not chosen:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown client")
        return AuditLog.tenant_id.in_(chosen)
    return sa.or_(
        AuditLog.tenant_id.in_(tenant_ids),
        sa.and_(AuditLog.tenant_id.is_(None), AuditLog.target == f"partner:{partner_id}"),
    )


def _base_stmt(
    scope: sa.ColumnElement[bool],
    *,
    actor: str | None,
    action: str | None,
    after: datetime | None,
    before: datetime | None,
    actions: list[str] | None = None,
    view: AuditView = "all",
) -> sa.Select[tuple[AuditLog]]:
    stmt = sa.select(AuditLog).where(scope, AuditLog.action.notin_(INTERNAL_ACTIONS))
    if view == "changes":
        stmt = stmt.where(AuditLog.action.notin_(ACCESS_ACTIONS))
    if actions is not None:
        # Spec 029: «filtrar por categoría» (spec 017 R11.5). An unknown
        # category is an empty list, and an empty IN matches nothing.
        stmt = stmt.where(AuditLog.action.in_(actions))
    if actor == AUPHERE_FILTER:
        # Spec 030 y 052: el equipo de Auphere también escribe ``operator:<correo>``.
        stmt = stmt.where(sa.or_(AuditLog.actor.like("admin:%"), AuditLog.actor.like("operator:%")))
    elif actor:
        stmt = stmt.where(AuditLog.actor.ilike(f"%{actor}%"))
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    if after is not None:
        stmt = stmt.where(AuditLog.created_at >= after)
    if before is not None:
        stmt = stmt.where(AuditLog.created_at < before)
    return stmt


@router.get("/vocabulary", response_model=AuditVocabularyOut)
async def audit_vocabulary(
    _principal: ConsolePrincipal = Depends(require_console_principal("audit:read")),
    session: AsyncSession = Depends(get_db_session),
    lang: str = Query(default="en", pattern="^(es|en)$"),
) -> AuditVocabularyOut:
    vocab = await load_vocabulary(session)
    return AuditVocabularyOut(
        lang=lang,
        entries=[
            AuditVocabularyEntryOut(
                action=v.action, category=v.category, severity=v.severity, summary=v.summary(lang)
            )
            for v in sorted(vocab.values(), key=lambda v: (v.category, v.action))
        ],
    )


#: Rows written about a client that are Auphere's own monitoring, not
#: something the partner did or can act on.
INTERNAL_ACTIONS: tuple[str, ...] = ("isolation.violation_detected",)


def _actions_of(vocab: dict[str, VocabEntry], category: str | None) -> list[str] | None:
    if not category:
        return None
    return [v.action for v in vocab.values() if v.category == category]


#: Categories a partner never sees in its own trail: impersonation and
#: tickets are written for Auphere, and the old severity-named ones have no
#: action left. They stay out of the filter so it never offers an empty list.
_HIDDEN_CATEGORIES = frozenset({"admin", "critical", "info", "warning"})


@router.get("/filters", response_model=AuditFiltersOut)
async def audit_filters(
    principal: ConsolePrincipal = Depends(require_console_principal("audit:read")),
    session: AsyncSession = Depends(get_db_session),
    lang: str = Query(default="en", pattern="^(es|en)$"),
) -> AuditFiltersOut:
    """Spec 029: what the filter bar offers, chosen from a list instead of
    typed from memory — the partner's clients, its team (plus the Companion
    and Auphere) and the categories with their business names."""
    partner_id = principal.partner.id
    mappings = await partner_mappings(session, partner_id)
    vocab = await load_vocabulary(session)
    async with session.begin():
        members = (
            await session.execute(
                sa.select(PartnerMembership.email, PartnerMembership.display_name)
                .where(PartnerMembership.partner_id == partner_id)
                .order_by(PartnerMembership.email)
            )
        ).all()
    present = {v.category for v in vocab.values()} - _HIDDEN_CATEGORIES
    categories = sorted(
        (
            AuditFilterOptionOut(value=c, label=CATEGORY_LABELS[c][lang])
            for c in present
            if c in CATEGORY_LABELS
        ),
        key=lambda o: o.label,
    )
    people = [
        AuditFilterOptionOut(value=str(email), label=str(name or email))
        for email, name in members
        if email
    ]
    people += [
        AuditFilterOptionOut(value="companion:", label=COMPANION_ACTOR),
        AuditFilterOptionOut(value=AUPHERE_FILTER, label="Auphere"),
    ]
    clients = sorted(
        (
            AuditFilterOptionOut(
                value=m.external_client_ref, label=m.client_name or m.external_client_ref
            )
            for m in mappings
        ),
        key=lambda o: o.label.lower(),
    )
    return AuditFiltersOut(categories=categories, people=people, clients=clients)


@router.get("", response_model=AuditPageOut)
async def list_audit(
    principal: ConsolePrincipal = Depends(require_console_principal("audit:read")),
    session: AsyncSession = Depends(get_db_session),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    actor: str | None = Query(default=None, max_length=255, description="Substring match"),
    action: str | None = Query(default=None, max_length=80, description="Prefix match"),
    client: str | None = Query(default=None, max_length=255, description="external_client_ref"),
    category: str | None = Query(default=None, max_length=40, description="Vocabulary category"),
    after: datetime | None = Query(default=None),
    before: datetime | None = Query(default=None),
    lang: str = Query(default="en", pattern="^(es|en)$"),
    person: str | None = Query(default=None, max_length=255, description="Spec 047: = actor"),
    days: Literal["7", "30", "90", "all"] | None = Query(default=None),
    group: bool = Query(default=True, description="«{n} más como esta»"),
    view: AuditView = Query(
        default="all", description="Spec 073: «changes» deja fuera los accesos"
    ),
) -> AuditPageOut:
    actor = actor or person
    after = _since(days) or after
    partner_id = principal.partner.id
    mappings = await partner_mappings(session, partner_id)
    by_tenant = {m.tenant_id: m for m in mappings}
    names_by_ref = {m.external_client_ref: m.client_name for m in mappings if m.client_name}
    vocab = await load_vocabulary(session)
    people = await audit_people(session, partner_id)
    emails = people.emails
    connectors = await connector_display_names(session)
    stmt = _base_stmt(
        _scope_filter(partner_id, mappings, client),
        actor=actor,
        action=action,
        after=after,
        before=before,
        actions=_actions_of(vocab, category),
        view=view,
    )
    if cursor:
        c_ts, c_id = _decode_cursor(cursor)
        stmt = stmt.where(
            sa.or_(
                AuditLog.created_at < c_ts,
                sa.and_(AuditLog.created_at == c_ts, AuditLog.id < c_id),
            )
        )
    async with reporting_transaction(session):
        rows = (
            (
                await session.execute(
                    stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)
                )
            )
            .scalars()
            .all()
        )

    has_more = len(rows) > limit
    rows = rows[:limit]
    clocks = await _clocks(_hour_tenants(rows, by_tenant))
    items: list[AuditEntryOut] = []
    keys: list[tuple[str, str, str, str]] = []
    for row in rows:
        mapping = by_tenant.get(row.tenant_id) if row.tenant_id else None
        client_name = mapping.client_name if mapping else None
        entry = vocab.get(row.action)
        keys.append(
            (row.actor, row.action, str(row.tenant_id or ""), row.created_at.date().isoformat())
        )
        items.append(
            AuditEntryOut(
                id=row.id,
                at=row.created_at,
                actor=_human_actor(row.actor, emails),
                actor_kind=actor_kind(row.actor),
                actor_name=actor_display(row.actor, people),
                actor_scope=actor_scope(row.actor),
                origin=origin_of(row),
                action=row.action,
                category=entry.category if entry else None,
                severity=entry.severity if entry else "info",
                sensitive=bool(entry and entry.severity == "critical"),
                target=row.target,
                external_client_ref=mapping.external_client_ref if mapping else None,
                client_name=client_name,
                summary=summarise(
                    row,
                    client_name,
                    vocab,
                    lang,
                    emails,
                    names_by_ref=names_by_ref,
                    connector_names=connectors,
                    partner_name=principal.partner.name,
                    actor_label=actor_display(row.actor, people),
                    clock=clocks.get(row.tenant_id) if row.tenant_id else None,
                ),
            )
        )
    next_cursor = _encode_cursor(rows[-1].created_at, rows[-1].id) if has_more and rows else None
    if group:
        items = group_similar(items, keys)
    return AuditPageOut(items=items, next_cursor=next_cursor)


def _since(days: str | None) -> datetime | None:
    """El periodo de la Auditoría: 7, 30 o 90 días, o todo (49.1)."""
    if days is None or days == "all":
        return None
    from datetime import UTC, timedelta

    return datetime.now(UTC) - timedelta(days=int(days))


_CSV_HEADERS: dict[str, list[str]] = {
    "en": ["at", "actor", "action", "client_ref", "client_name", "target", "summary"],
    "es": ["fecha", "actor", "accion", "ref_cliente", "cliente", "objetivo", "resumen"],
}


@router.get("/export.csv", response_class=StreamingResponse)
async def export_audit_csv(
    principal: ConsolePrincipal = Depends(require_console_principal("audit:read")),
    session: AsyncSession = Depends(get_db_session),
    actor: str | None = Query(default=None, max_length=255),
    action: str | None = Query(default=None, max_length=80),
    client: str | None = Query(default=None, max_length=255),
    category: str | None = Query(default=None, max_length=40),
    after: datetime | None = Query(default=None),
    before: datetime | None = Query(default=None),
    lang: str = Query(default="en", pattern="^(es|en)$"),
    limit: int = Query(default=10_000, ge=1, le=100_000),
    person: str | None = Query(default=None, max_length=255),
    days: Literal["7", "30", "90", "all"] | None = Query(default=None),
    view: AuditView = Query(default="all"),
) -> StreamingResponse:
    actor = actor or person
    after = _since(days) or after
    partner_id = principal.partner.id
    mappings = await partner_mappings(session, partner_id)
    by_tenant = {m.tenant_id: m for m in mappings}
    names_by_ref = {m.external_client_ref: m.client_name for m in mappings if m.client_name}
    vocab = await load_vocabulary(session)
    connectors = await connector_display_names(session)
    partner_name = principal.partner.name
    # Se carga ENTERO antes de abrir el flujo: dentro del generador no hay
    # sesión libre para una consulta más, y resolver fila a fila sería un
    # N+1 sobre una exportación de hasta cien mil filas.
    people = await audit_people(session, partner_id)
    emails = people.emails
    stmt = (
        _base_stmt(
            _scope_filter(partner_id, mappings, client),
            actor=actor,
            action=action,
            after=after,
            before=before,
            actions=_actions_of(vocab, category),
            view=view,
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )

    async def _rows() -> AsyncIterator[bytes]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(_CSV_HEADERS[lang])
        yield buf.getvalue().encode("utf-8-sig")
        buf.seek(0)
        buf.truncate()
        # Spec 091: the clocks the rows ask for, read once per business and in a
        # session of their own (this one is streaming).
        clocks: dict[uuid.UUID, BusinessClock] = {}
        async with reporting_transaction(session):
            result = await session.stream_scalars(stmt.execution_options(yield_per=500))
            async for row in result:
                mapping = by_tenant.get(row.tenant_id) if row.tenant_id else None
                client_name = mapping.client_name if mapping else None
                wanted = _hour_tenants([row], by_tenant) - clocks.keys()
                if wanted:
                    clocks |= await _clocks(wanted)
                writer.writerow(
                    [
                        csv_safe(v)
                        for v in [
                            row.created_at.isoformat(),
                            actor_display(row.actor, people),
                            row.action,
                            mapping.external_client_ref if mapping else "",
                            client_name or "",
                            row.target,
                            summarise(
                                row,
                                client_name,
                                vocab,
                                lang,
                                emails,
                                names_by_ref=names_by_ref,
                                connector_names=connectors,
                                partner_name=partner_name,
                                actor_label=actor_display(row.actor, people),
                                clock=clocks.get(row.tenant_id) if row.tenant_id else None,
                            ),
                        ]
                    ]
                )
                yield buf.getvalue().encode("utf-8")
                buf.seek(0)
                buf.truncate()

    return StreamingResponse(
        _rows(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-{lang}.csv"'},
    )
