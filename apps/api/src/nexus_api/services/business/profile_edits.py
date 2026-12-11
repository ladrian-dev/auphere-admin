"""Las ediciones de los datos básicos, las políticas y las redes — spec 047 (T063, T069).

Tres secciones de la ficha sin tabla propia que viven en ``tenants``,
``partner_tenants``, ``business_profiles`` y ``business_links``. Cada función
valida, escribe sus filas y anota la escritura con ``writes.write_section``
(historial, procedencia, revisión, auditoría, aviso y recompilación):

- :func:`update_basics`: lo que edita el modal «Editar cliente» (requisito 6.1):
  nombre, nicho, información, web, país, zona horaria (IANA, validada aquí, 6.2),
  moneda de los precios y «Solo UE»; y, desde la enmienda del 2026-10-29, el
  sector que fija una persona (requisito 57.5; lo que identifica el sistema lo
  escribe ``sector.py`` sin pasar por aquí, D58). La moneda de la bolsa no se cambia aquí: con
  saldo dentro exige convertirlo (6.7), y eso es de la ola 7 (``PUT
  /bag/currency``). El nombre vive en ``tenants`` y en ``partner_tenants``;
  cambiarlo cambia los dos.
- :func:`update_policies`: cancelación, pagos, señal y no presentarse (≤ 1.000
  cada una). La ruta ``PUT /policies`` (de la consola de Negocio) llama aquí.
- :func:`put_links`: la web y las redes (requisito 12.4), con la normalización
  del alta (``links.link_from_choice``). Lo que ya estaba conserva su id y su
  procedencia; la web del negocio sigue a la primera web de la lista.
- :func:`set_business_clock` (spec 091, research D9): el formato de hora elegido
  en la ficha, ``business_profiles.time_format``. Es su única escritura. Como un
  cambio de país, cambia cómo dice las horas el agente: recompila los agentes
  vivos sin versión nueva ni pasada de pruebas y, al confirmar, avisa al worker
  para que suelte el reloj que guarda en su ``AgentBundle``
  (:func:`_recompile_and_announce`, requisito 1.7).
- :func:`set_business_zone` (spec 091, research D9): la única escritura que cambia
  la zona de un negocio, en ``tenants`` y en ``business_profiles`` a la vez, con el
  mismo final (requisitos 7.1 y 7.3). La llaman :func:`update_basics` y el panel.

Y los adaptadores de las tres para deshacer y para aplicar propuestas
(``writes.register_section_adapter``).

**Lo que dispara una persona** (enmienda del 2026-10-29), nunca lo que escribe el
lector ni el constructor: una web nueva o una red añadida encola una lectura
(requisito 59.6: se relee cuando cambia, no cada semana); un nicho o una
información distintos, que se vuelva a identificar el sector (57.2); y un sector
distinto, el constructor del cliente (60.1). Todo se encola al confirmar.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast

import sqlalchemy as sa
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.errors import IsolationViolation
from nexus_api.core.tenant_context import require_current_tenant
from nexus_api.db.models import AuditLog, PartnerTenant, Tenant
from nexus_api.db.models.business import BusinessLink, BusinessProfile
from nexus_api.services.business import client_spec, compilation
from nexus_api.services.business import sector as sector_service
from nexus_api.services.business.links import MAX_LINKS, link_from_choice
from nexus_api.services.business.profile import (
    DEFAULT_WALLET_CURRENCY,
    INFO_MAX,
    NAME_MAX,
    NICHE_MAX,
    NICHE_MIN,
    clean_name,
    is_valid_timezone,
)
from nexus_api.services.business.sections import Actor, bump_content_rev, touch_section
from nexus_api.services.business.writes import (
    NothingWritten,
    Op,
    SectionWritten,
    WriteContext,
    after_commit,
    audit_actor_of,
    mark_tests_stale,
    register_section_adapter,
    write_section,
)

log = structlog.get_logger(__name__)

POLICY_KEYS: Final[tuple[str, ...]] = ("cancellation", "payments", "deposit", "no_show")
POLICY_MAX: Final = 1000
#: Los campos de los datos básicos que se editan (``/business/<campo>``).
BASICS_FIELDS: Final[tuple[str, ...]] = (
    "name",
    "niche",
    "info",
    "website",
    "country",
    "timezone",
    "price_currency",
    "wallet_currency",
    "eu_only",
    "sector",
    "time_format",
)
#: Spec 091 (1.5): lo que se elige en la ficha. «country» es «Según el país» y se
#: guarda como ``NULL`` (data-model §4).
TimeFormatChoice = Literal["country", "12h", "24h"]
TIME_FORMAT_CHOICES: Final[tuple[str, ...]] = ("country", "12h", "24h")
#: Quien escribe es una persona: lo que escribe dispara lecturas, el sector y el
#: constructor. El lector (``system``) y el constructor (``builder``), no.
PERSON_KINDS: Final[frozenset[str]] = frozenset({"partner_member", "client_user", "operator"})
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


class InvalidField(ValueError):
    """Un dato que no vale: ``field`` y un código cerrado (la consola pone las palabras)."""

    def __init__(self, field: str, code: str) -> None:
        super().__init__(f"{field}: {code}")
        self.field = field
        self.code = code


class BagCurrencyLocked(Exception):
    """La moneda de la bolsa se cambia desde Consumo, con su conversión (ola 7)."""


class NoBusinessProfile(LookupError):
    """Un cliente de antes de la 047, sin ficha todavía."""


@dataclass(frozen=True)
class Edited:
    """Lo que dejó una edición: lo escrito (``None`` si nada cambió) y qué cambió."""

    written: SectionWritten | None
    changed: list[str] = field(default_factory=list)
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)


async def _ensure_profile(session: AsyncSession) -> None:
    """Un cliente de antes de la 047 estrena su ficha al editarlo
    (``hours.ensure_profile``: nace marcada «Migrado»)."""
    try:
        from nexus_api.services.business.hours import ensure_profile
    except ImportError:  # pragma: no cover - el servicio de horario es de esta ola
        return
    await ensure_profile(session)


async def _profile(session: AsyncSession) -> BusinessProfile:
    profile = await session.get(BusinessProfile, require_current_tenant())
    if profile is None:
        raise NoBusinessProfile
    return profile


# ── datos básicos ──────────────────────────────────────────────────────────────


def _clean_basics(changes: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if key not in BASICS_FIELDS:
            raise InvalidField(key, "unknown_field")
        if key == "name":
            name = clean_name(str(value or ""))
            if not 1 <= len(name) <= NAME_MAX:
                raise InvalidField("name", "length")
            out[key] = name
        elif key == "niche":
            niche = " ".join(str(value or "").split())
            if not NICHE_MIN <= len(niche) <= NICHE_MAX:
                raise InvalidField("niche", "length")
            out[key] = niche
        elif key == "info":
            info = (str(value) if value is not None else "").strip()
            if len(info) > INFO_MAX:
                raise InvalidField("info", "length")
            out[key] = info or None
        elif key == "website":
            site = (str(value) if value is not None else "").strip()
            if site and (len(site) > 300 or not re.match(r"^https?://", site, re.I)):
                raise InvalidField("website", "invalid_url")
            out[key] = site or None
        elif key == "country":
            if value is not None and not _COUNTRY.match(str(value)):
                raise InvalidField("country", "invalid_country")
            out[key] = value
        elif key == "timezone":
            if not is_valid_timezone(value):
                raise InvalidField("timezone", "invalid_timezone")
            out[key] = value
        elif key == "price_currency":
            if value is not None and not _CURRENCY.match(str(value)):
                raise InvalidField("price_currency", "invalid_currency")
            out[key] = value
        elif key == "wallet_currency":
            if value not in ("EUR", "USD"):
                raise InvalidField("wallet_currency", "invalid_currency")
            if value != DEFAULT_WALLET_CURRENCY:
                raise BagCurrencyLocked
        elif key == "eu_only":
            out[key] = bool(value)
        elif key == "sector":
            try:
                out[key] = sector_service.written(value)
            except sector_service.SectorInvalid as exc:
                raise InvalidField("sector", exc.code) from exc
        elif key == "time_format":
            # En la API, ``null`` es «no viene» (contrato §La ficha): no cambia nada.
            if value is None:
                continue
            if value not in TIME_FORMAT_CHOICES:
                raise InvalidField("time_format", "invalid_time_format")
            out[key] = value
    return out


def stored_format(profile: BusinessProfile) -> TimeFormatChoice:
    """El formato elegido, como lo dice la API: ``NULL`` es «country»."""
    return cast(TimeFormatChoice, profile.time_format or "country")


async def _basics_view(session: AsyncSession, profile: BusinessProfile) -> dict[str, Any]:
    """La vista de los datos básicos del ``ClientSpec`` más el formato elegido,
    que no va en el ``ClientSpec`` pero sí en el historial, la auditoría y el
    deshacer, como cualquier otro campo de la sección (contrato §La ficha)."""
    view = dict((await client_spec.section_view(session, "basics"))["business"] or {})
    view["time_format"] = stored_format(profile)
    return view


async def update_basics(
    session: AsyncSession,
    changes: Mapping[str, Any],
    *,
    actor: Actor,
    expected_revision: int | None = None,
    audit_actor: str | None = None,
    source: str = "person",
    kind: str = "edit",
    review: str = "confirmed",
    source_url: str | None = None,
    undo_of: Any = None,
    audit: bool = True,
    services_noted_by_caller: bool = False,
) -> Edited:
    """Los datos básicos del cliente del contexto. Valida todo antes de
    escribir nada (``InvalidField``, ``BagCurrencyLocked``).

    ``services_noted_by_caller``: quien llama ya está escribiendo Servicios con su
    revisión (un importe con la moneda elegida en el modal), y subirla aquí lo haría
    chocar consigo mismo."""
    clean = _clean_basics(changes)
    tenant_id = require_current_tenant()
    await _ensure_profile(session)
    profile = await _profile(session)
    tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None  # el contexto viene de un cliente que existe
    before = await _basics_view(session, profile)
    from nexus_api.services.business import services_catalog

    currency_before = await services_catalog.known_currency(session)

    for key, value in clean.items():
        if key == "name":
            tenant.name = value
            mapping = await session.scalar(
                sa.select(PartnerTenant).where(PartnerTenant.tenant_id == tenant_id)
            )
            if mapping is not None:
                mapping.client_name = value
        elif key == "sector":
            profile.sector = value
        elif key in ("timezone", "time_format"):
            # Sus únicas escrituras son ``set_business_zone`` y
            # ``set_business_clock``, después del bucle (spec 091, 7.3).
            continue
        else:
            setattr(profile, key, value)
    await session.flush()
    # Spec 091 (1.7, 7.1): la zona, el formato elegido o un país que trae otro
    # cambian cómo dice las horas el agente. Con el resto ya escrito, para que la
    # recompilación lo vea todo.
    announced = False
    if "timezone" in clean:
        announced = await set_business_zone(session, tenant_id, str(clean["timezone"]), actor=actor)
    if "time_format" in clean:
        chosen = cast(TimeFormatChoice, clean["time_format"])
        announced = await set_business_clock(session, tenant_id, chosen, actor=actor) or announced
    after = await _basics_view(session, profile)
    changed = [k for k in BASICS_FIELDS if before.get(k) != after.get(k)]
    if not changed:
        return Edited(written=None, changed=[], before=before, after=after)
    # Spec 055 (D3): los servicios siguen a la moneda del negocio. Antes de anotar
    # Datos básicos, que es lo que recompila lo que leen los agentes.
    currency_now = clean.get("price_currency") if "price_currency" in changed else None
    moved = await services_catalog.move_to_currency(session, currency_now) if currency_now else 0
    written = await write_section(
        session,
        "basics",
        actor=actor,
        before={"business": before},
        after={"business": after},
        pointers=[f"/business/{k}" for k in changed],
        source=source,
        kind=kind,
        expected_revision=expected_revision,
        state="complete",
        source_url=source_url,
        review=review,
        audit_actor=audit_actor,
        undo_of=undo_of,
        audit=audit,
    )
    if currency_now:
        # La revisión sube para que un modal abierto choque con su conflicto; no deja
        # entrada propia en el historial porque se deshace al deshacer Datos básicos.
        if not services_noted_by_caller:
            await touch_section(session, "services", actor=actor)
            await mark_tests_stale(session, sections=["services"])
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor=audit_actor or audit_actor_of(actor),
                action="business.price_currency_changed",
                target="business:services",
                before_json={"currency": currency_before},
                after_json={"currency": currency_now, "services": moved},
            )
        )
        await session.flush()
    if "country" in changed and not announced:
        # Spec 091 (1.7): con «Según el país», otro país puede traer otro formato.
        # Después de ``write_section``: un 412 no recompila nada.
        await _recompile_and_announce(session)
    if actor.kind in PERSON_KINDS:
        await _after_person_basics(session, changed, after, actor=actor)
    return Edited(written=written, changed=changed, before=before, after=after)


# ── el formato de hora (spec 091, research D9) ─────────────────────────────────


async def _announce(tenant_id: uuid.UUID) -> None:
    """``<tenant_id>`` en el canal del worker (``PROMOTE_CHANNEL``, el mismo que
    ``compilation.INVALIDATE_CHANNEL``): suelta el ``AgentBundle`` de todos los
    agentes del negocio, con su zona y su reloj. Lo que avisa la recompilación
    (``<tenant>:<agent>``, solo si el prompt cambió) no basta: un negocio sin
    horario en la ficha tiene el mismo prompt en 12 h y en 24 h, pero la hora de
    su turno cambia."""
    from nexus_api.core import redis_client

    try:
        await redis_client.get_redis().publish(compilation.INVALIDATE_CHANNEL, str(tenant_id))
    except Exception as exc:  # riesgo de caché vieja, nunca de lo escrito
        log.warning(
            "business.clock.announce_failed",
            tenant_id=str(tenant_id),
            error_kind=type(exc).__name__,
        )


async def _recompile_and_announce(session: AsyncSession) -> None:
    """El final común de un cambio que mueve cómo dice las horas el negocio del
    contexto (research D9, pasos 2 y 3): la recompilación de cada ficha
    (``bump_content_rev`` + ``recompile_active_versions``, como
    ``writes.write_section``), que reescribe la versión activa en su sitio, sin
    versión nueva ni pasada de pruebas; y el aviso al worker **después de
    confirmar** (``writes.after_commit``: nunca si hace rollback, ni si se deshace
    el *savepoint* donde se pidió).

    Un negocio sin ficha (de antes de la 047, o dado de alta en el panel) no tiene
    nada que compilar: su prompt no lleva datos de la ficha. Solo se avisa, para
    que el worker suelte la zona que guarda en su ``AgentBundle``."""
    tenant_id = require_current_tenant()
    await session.flush()
    if await session.get(BusinessProfile, tenant_id) is not None:
        content_rev = await bump_content_rev(session)
        await compilation.recompile_active_versions(session, content_rev=content_rev)

    async def announce() -> None:
        await _announce(tenant_id)

    after_commit(session, announce)


async def set_business_clock(
    session: AsyncSession, tenant_id: uuid.UUID, chosen: TimeFormatChoice, *, actor: Actor
) -> bool:
    """La única escritura de ``business_profiles.time_format`` (data-model §4):
    «country» guarda ``NULL``. ``tenant_id`` es el del contexto, y se comprueba:
    nunca escribe otro negocio. Si cambió, recompila y avisa al worker
    (:func:`_recompile_and_announce`). Devuelve si cambió.

    No deja historial: quien lo llama desde la ficha (:func:`update_basics`) lo
    anota con ``write_section`` como cualquier otro campo de los datos básicos."""
    if tenant_id != require_current_tenant():
        raise IsolationViolation("set_business_clock: tenant_id is not the one in context")
    if chosen not in TIME_FORMAT_CHOICES:
        raise InvalidField("time_format", "invalid_time_format")
    stored = None if chosen == "country" else chosen
    profile = await _profile(session)
    if profile.time_format == stored:
        return False
    profile.time_format = stored
    await session.flush()
    log.info(
        "business.clock.chosen",
        tenant_id=str(tenant_id),
        time_format=chosen,
        actor_kind=actor.kind,
        origin=actor.origin,
    )
    await _recompile_and_announce(session)
    return True


async def set_business_zone(
    session: AsyncSession, tenant_id: uuid.UUID, zone: str, *, actor: Actor
) -> bool:
    """La única escritura que **cambia** la zona de un negocio (research D9,
    requisitos 7.1 y 7.3; las altas nacen con la suya). En una sola operación:

    1. ``tenants.timezone`` y, si ya tiene ficha, ``business_profiles.timezone``.
       Sin ficha no se crea una: ``ensure_profile`` copiaría el mercado al país y
       le cambiaría el formato; cuando nazca, nacerá con esta zona;
    2. las rutinas del negocio, a la zona nueva (spec 082, 3.7: su hora es local);
    3. :func:`_recompile_and_announce`: recompila los agentes vivos y, al
       confirmar, avisa al worker para que suelte su zona y su reloj.

    ``tenant_id`` es el del contexto, y se comprueba: nunca escribe otro negocio.
    La zona es IANA exacta (``is_valid_timezone``), o ``InvalidField``. Solo
    vuelve sin hacer nada si el negocio y la ficha ya la tienen: una ficha que
    se quedó con otra (el panel escribía solo el negocio) se iguala al volver a
    guardar. Devuelve si escribió.

    No deja historial: quien lo llama desde la ficha (:func:`update_basics`) lo
    anota con ``write_section``; el panel, con su ``tenant.update``."""
    if tenant_id != require_current_tenant():
        raise IsolationViolation("set_business_zone: tenant_id is not the one in context")
    if not is_valid_timezone(zone):
        raise InvalidField("timezone", "invalid_timezone")
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise LookupError("unknown business")
    profile = await session.get(BusinessProfile, tenant_id)
    if tenant.timezone == zone and (profile is None or profile.timezone == zone):
        return False
    tenant.timezone = zone
    if profile is not None:
        profile.timezone = zone
    await session.flush()
    from nexus_api.services.schedules import service as schedules

    await schedules.recompute_for_tenant(session, tenant_id)
    log.info(
        "business.zone.changed",
        tenant_id=str(tenant_id),
        timezone=zone,
        actor_kind=actor.kind,
        origin=actor.origin,
    )
    await _recompile_and_announce(session)
    return True


async def _after_person_basics(
    session: AsyncSession, changed: Sequence[str], after: Mapping[str, Any], *, actor: Actor
) -> None:
    """Lo que dispara una persona al cambiar los datos básicos (ver el módulo)."""
    if "website" in changed and after.get("website"):
        await _read_again(session, created_by=actor.id)
    if "niche" in changed or "info" in changed:
        # T217: una por hora como mucho; lo de dentro de la hora queda pendiente.
        await sector_service.request_after_edit(session)
    if "sector" in changed:
        from nexus_api.services.builder.client_profile import launch_client_builder

        await launch_client_builder(session, reason="sector")


async def _read_again(session: AsyncSession, *, created_by: str | None) -> None:
    """Requisito 59.6: la web o las redes cambiaron, se vuelven a leer (una sola
    lectura viva a la vez)."""
    from nexus_api.services.business.reader import NothingToRead
    from nexus_api.services.business.sources import request_site_read
    from nexus_api.services.jobs import enqueue_after_commit

    try:
        job, created = await request_site_read(session, created_by=created_by)
    except NothingToRead:
        return
    if created:
        enqueue_after_commit(session, job)


# ── políticas ──────────────────────────────────────────────────────────────────


async def update_policies(
    session: AsyncSession,
    values: Mapping[str, str | None],
    *,
    actor: Actor,
    expected_revision: int | None = None,
    replace: bool = False,
    audit_actor: str | None = None,
    source: str = "person",
    kind: str = "edit",
    review: str = "confirmed",
    source_url: str | None = None,
    undo_of: Any = None,
) -> Edited:
    """Cancelación, pagos, señal y no presentarse. ``None`` o vacío quita la
    política; ``replace`` deja solo las que llegan."""
    for key, value in values.items():
        if key not in POLICY_KEYS:
            raise InvalidField(f"policies.{key}", "unknown_field")
        if value is not None and len(str(value)) > POLICY_MAX:
            raise InvalidField(f"policies.{key}", "length")
    if actor.kind == "builder":
        # Lo mismo diría ``write_section``, pero antes de tocar las filas.
        from nexus_api.services.business.writes import BuilderWritesOnlyByProposal

        raise BuilderWritesOnlyByProposal("the builder proposes")
    # Una respuesta del constructor puede ser lo primero que se escribe en la
    # ficha de un cliente de antes de la 047 (recorrido UI: era un 500).
    await _ensure_profile(session)
    profile = await _profile(session)
    before = dict((await client_spec.section_view(session, "policies"))["policies"] or {})
    current: dict[str, Any] = {} if replace else dict(profile.policies or {})
    for key, value in values.items():
        text = " ".join(str(value).split()) if value is not None else ""
        if text:
            current[key] = text
        else:
            current.pop(key, None)
    profile.policies = current
    await session.flush()
    after = dict((await client_spec.section_view(session, "policies"))["policies"] or {})
    changed = [k for k in POLICY_KEYS if before.get(k) != after.get(k)]
    if not changed:
        return Edited(written=None, changed=[], before=before, after=after)
    written = await write_section(
        session,
        "policies",
        actor=actor,
        before={"policies": before},
        after={"policies": after},
        pointers=[f"/policies/{k}" for k in changed if k in after],
        source=source,
        kind=kind,
        expected_revision=expected_revision,
        state="complete" if after else "optional",
        source_url=source_url,
        review=review,
        audit_actor=audit_actor,
        undo_of=undo_of,
    )
    return Edited(written=written, changed=changed, before=before, after=after)


# ── la web y las redes ─────────────────────────────────────────────────────────


def _link_key(network: str, url: str | None, handle: str | None) -> tuple[str, str]:
    return (network, (handle or url or "").lower().rstrip("/"))


async def put_links(
    session: AsyncSession,
    links: Sequence[Mapping[str, Any]],
    *,
    actor: Actor,
    expected_revision: int | None = None,
    audit_actor: str | None = None,
    source: str = "person",
    kind: str = "edit",
    review: str = "confirmed",
    source_url: str | None = None,
    undo_of: Any = None,
) -> Edited:
    """La lista entera de la web y las redes (requisito 12.4)."""
    if len(links) > MAX_LINKS:
        raise InvalidField("links", "too_many")
    wanted: list[tuple[tuple[str, str], str, str | None, str | None]] = []
    seen: set[tuple[str, str]] = set()
    for i, raw in enumerate(links):
        link = link_from_choice(
            str(raw.get("network") or ""), url=raw.get("url"), handle=raw.get("handle")
        )
        if link is None:
            raise InvalidField(f"links.{i}", "invalid_link")
        key = _link_key(link.network, link.url, link.handle)
        if key in seen:
            continue
        seen.add(key)
        wanted.append((key, link.network, link.url, link.handle))

    tenant_id = require_current_tenant()
    profile = await _profile(session)
    before = (await client_spec.section_view(session, "links"))["links"]
    rows = (
        await session.scalars(sa.select(BusinessLink).where(BusinessLink.tenant_id == tenant_id))
    ).all()
    existing = {_link_key(r.network, r.url, r.handle): r for r in rows}
    for key, row in existing.items():
        if key not in seen:
            await session.delete(row)
    await session.flush()
    added: list[BusinessLink] = []
    for key, network, url, handle in wanted:
        if key in existing:
            continue
        row = BusinessLink(tenant_id=tenant_id, network=network, url=url, handle=handle)
        session.add(row)
        added.append(row)
    await session.flush()
    first_web = next((url for _k, network, url, _h in wanted if network == "web" and url), None)
    old_webs = {r.url for r in rows if r.network == "web"}
    if profile.website is None or profile.website in old_webs:
        profile.website = first_web
    await session.flush()
    after = (await client_spec.section_view(session, "links"))["links"]
    if [_strip_id(x) for x in before] == [_strip_id(x) for x in after]:
        return Edited(written=None, changed=[], before={"links": before}, after={"links": after})
    written = await write_section(
        session,
        "links",
        actor=actor,
        before={"links": before},
        after={"links": after},
        pointers=[f"/links/{row.id}" for row in added],
        source=source,
        kind=kind,
        expected_revision=expected_revision,
        state="complete" if after else "pending",
        source_url=source_url,
        review=review,
        audit_actor=audit_actor,
        undo_of=undo_of,
    )
    if added and actor.kind in PERSON_KINDS:
        await _read_again(session, created_by=actor.id)
    return Edited(
        written=written, changed=["links"], before={"links": before}, after={"links": after}
    )


def _strip_id(item: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k != "id"}


# ── adaptadores: deshacer y aplicar propuestas ─────────────────────────────────


def _unwrap(view: Mapping[str, Any] | None, key: str) -> dict[str, Any]:
    """La vista de una sección, con su clave del ClientSpec (``{"business": …}``,
    la de aquí y la de la lectura) o sin ella (la de ``basics.py``)."""
    if not view:
        return {}
    inner = view.get(key)
    return dict(inner) if isinstance(inner, Mapping) else dict(view)


def _kw(ctx: WriteContext) -> dict[str, Any]:
    return {
        "actor": ctx.actor,
        "audit_actor": ctx.audit_actor,
        "source": ctx.source,
        "kind": ctx.kind,
        "review": ctx.review,
        "source_url": ctx.source_url,
        "undo_of": ctx.undo_of,
    }


def _written(edited: Edited) -> SectionWritten:
    if edited.written is None:
        raise NothingWritten
    return edited.written


async def _restore_basics(
    session: AsyncSession, view: Mapping[str, Any] | None, ctx: WriteContext
) -> SectionWritten:
    target = _unwrap(view, "business")
    changes = {k: target.get(k) for k in BASICS_FIELDS if k != "wallet_currency" and k in target}
    for k in ("info", "website", "country", "price_currency"):
        changes.setdefault(k, None)
    return _written(await update_basics(session, changes, **_kw(ctx)))


async def _apply_basics(
    session: AsyncSession, ops: Sequence[Op], ctx: WriteContext
) -> SectionWritten:
    changes: dict[str, Any] = {}
    for op in ops:
        key, rest = client_spec.split_pointer(op.path)
        if key != "business" or len(rest) != 1 or op.op != "replace":
            raise InvalidField(op.path, "invalid_pointer")
        value = op.value
        if rest[0] == "sector" and isinstance(value, Mapping):
            # Lo decide la persona que acepta (57.3): lo aceptado conserva de dónde
            # salió; lo editado a mano es suyo, con confianza 1.
            value = (
                dict(value)
                if ctx.source != "person"
                else {
                    "key": value.get("key"),
                    "label": value.get("label"),
                }
            )
            value["decided_by"] = "person"
        changes[rest[0]] = value
    return _written(await update_basics(session, changes, **_kw(ctx)))


async def _restore_policies(
    session: AsyncSession, view: Mapping[str, Any] | None, ctx: WriteContext
) -> SectionWritten:
    target = _unwrap(view, "policies")
    values: dict[str, str | None] = {k: target.get(k) for k in POLICY_KEYS}
    return _written(await update_policies(session, values, replace=True, **_kw(ctx)))


async def _apply_policies(
    session: AsyncSession, ops: Sequence[Op], ctx: WriteContext
) -> SectionWritten:
    values: dict[str, str | None] = {}
    for op in ops:
        key, rest = client_spec.split_pointer(op.path)
        if key != "policies" or op.op != "replace":
            raise InvalidField(op.path, "invalid_pointer")
        if not rest:
            for k in POLICY_KEYS:
                values[k] = (op.value or {}).get(k)
        elif len(rest) == 1:
            values[rest[0]] = None if op.value is None else str(op.value)
        else:
            raise InvalidField(op.path, "invalid_pointer")
    return _written(await update_policies(session, values, **_kw(ctx)))


async def _restore_links(
    session: AsyncSession, view: Mapping[str, Any] | None, ctx: WriteContext
) -> SectionWritten:
    target = list((view or {}).get("links") or [])
    return _written(await put_links(session, target, **_kw(ctx)))


async def _apply_links(
    session: AsyncSession, ops: Sequence[Op], ctx: WriteContext
) -> SectionWritten:
    current = (await client_spec.section_view(session, "links"))["links"]
    for op in ops:
        key, rest = client_spec.split_pointer(op.path)
        if key != "links":
            raise InvalidField(op.path, "invalid_pointer")
        if op.op == "add" and rest == ["-"]:
            current.append(dict(op.value or {}))
        elif op.op == "archive" and len(rest) == 1:
            current = [x for x in current if x.get("id") != rest[0]]
        else:
            raise InvalidField(op.path, "invalid_pointer")
    return _written(await put_links(session, current, **_kw(ctx)))


register_section_adapter("basics", restore=_restore_basics, apply=_apply_basics)
register_section_adapter("policies", restore=_restore_policies, apply=_apply_policies)
register_section_adapter("links", restore=_restore_links, apply=_apply_links)


__all__ = [
    "BASICS_FIELDS",
    "PERSON_KINDS",
    "POLICY_KEYS",
    "TIME_FORMAT_CHOICES",
    "BagCurrencyLocked",
    "Edited",
    "InvalidField",
    "NoBusinessProfile",
    "NothingWritten",
    "TimeFormatChoice",
    "put_links",
    "set_business_clock",
    "set_business_zone",
    "stored_format",
    "update_basics",
    "update_policies",
]
