"""Spec 086 (T024, requisitos 1.1, 1.3, 1.4 y 1.5) — una sola regla para
encontrar a una persona.

``find_person``: por BSUID; si no, por teléfono, en sus formas (``52``/``521``),
contra ``phone``, ``identifier`` y ``+identifier``; si no, por ``identifier``.
Con varias coincidencias, la más antigua. Nunca escribe.

``attach_phone``: guarda el teléfono en un contacto que no tiene, salvo que ya sea
de otro contacto del cliente o que el contacto tenga BSUID (se le escribe por él);
deja quién y cuándo en ``preferences``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Customer, Tenant, TenantPlan, TenantStatus
from nexus_api.services.contacts import attach_phone, find_person

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

BSUID = "MX.100000000000000001"
MX_521 = "5215512345678"  # como lo escribe WhatsApp
IG_ID = "17841400000000001"  # el id de Meta de una persona de Instagram
T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest_asyncio.fixture
async def tenants(db_session: AsyncSession) -> dict[str, uuid.UUID]:
    out: dict[str, uuid.UUID] = {}
    for label in ("a", "b"):
        tid = uuid.uuid4()
        db_session.add(
            Tenant(
                id=tid,
                name=f"Contactos {label}",
                slug=f"contactos-{label}-{tid.hex[:6]}",
                plan=TenantPlan.PRO,
                status=TenantStatus.ACTIVE,
            )
        )
        out[label] = tid
    await db_session.commit()
    return out


@asynccontextmanager
async def scoped(tid: uuid.UUID) -> AsyncIterator[AsyncSession]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, tid):
        yield s


async def _add(tid: uuid.UUID, identifier: str, *, age_days: int = 0, **kw: Any) -> uuid.UUID:
    async with scoped(tid) as s:
        c = Customer(
            tenant_id=tid,
            identifier=identifier,
            preferences=kw.pop("preferences", {}),
            created_at=T0 - timedelta(days=age_days),
            **kw,
        )
        s.add(c)
        await s.flush()
        return c.id


async def _find(tid: uuid.UUID, **kw: Any) -> uuid.UUID | None:
    async with scoped(tid) as s:
        found = await find_person(s, **kw)
        assert not s.dirty and not s.new, "find_person never writes"
        return found.id if found is not None else None


async def _get(tid: uuid.UUID, cid: uuid.UUID) -> Customer:
    async with scoped(tid) as s:
        c = await s.get(Customer, cid)
        assert c is not None
        return c


# ── find_person ─────────────────────────────────────────────────────────────


async def test_the_bsuid_comes_first(tenants) -> None:
    a = tenants["a"]
    by_bsuid = await _add(a, BSUID, bsuid=BSUID)
    by_phone = await _add(a, "56911112222", phone="56911112222", age_days=30)
    assert await _find(a, bsuid=BSUID, phone="+56911112222") == by_bsuid
    # Un BSUID que no es de nadie no corta: sigue por el teléfono.
    assert await _find(a, bsuid="MX.999", phone="+56911112222") == by_phone


async def test_the_phone_column_of_a_bsuid_contact_is_found(tenants) -> None:
    """BE-2: el teléfono de un contacto de WhatsApp con BSUID vive aparte del
    identificador; antes la agenda no lo miraba."""
    a = tenants["a"]
    ana = await _add(a, BSUID, bsuid=BSUID, phone="56911112222")
    assert await _find(a, phone="+56 9 1111 2222") == ana


async def test_mexico_52_finds_the_521_contact_and_back(tenants) -> None:
    a = tenants["a"]
    wa = await _add(a, BSUID, bsuid=BSUID, phone=MX_521)
    assert await _find(a, phone="+52 55 1234 5678") == wa
    agenda = await _add(a, "525598765432", phone="525598765432")
    assert await _find(a, phone="5215598765432") == agenda


async def test_the_phone_is_compared_with_the_identifier_with_and_without_plus(tenants) -> None:
    a = tenants["a"]
    bare = await _add(a, "56911112222")
    plus = await _add(a, "+56933334444")
    assert await _find(a, phone="+56 9 1111 2222") == bare
    assert await _find(a, phone="56933334444") == plus
    mx = await _add(a, f"+{MX_521}")
    assert await _find(a, phone="+52 (55) 1234-5678") == mx


async def test_then_the_identifier(tenants) -> None:
    a = tenants["a"]
    gali = await _add(a, IG_ID, name="Gali")
    assert await _find(a, identifier=IG_ID) == gali
    # Un teléfono que no es de nadie no corta: sigue por el identificador.
    assert await _find(a, phone="+34600111222", identifier=IG_ID) == gali


async def test_several_matches_give_the_oldest(tenants) -> None:
    a = tenants["a"]
    await _add(a, "MX.2", bsuid="MX.2", phone=MX_521, age_days=1)
    oldest = await _add(a, "525512345678", age_days=10)
    await _add(a, f"+{MX_521}", age_days=5)
    assert await _find(a, phone="+52 55 1234 5678") == oldest


async def test_same_age_gives_the_lowest_id(tenants) -> None:
    a = tenants["a"]
    one = await _add(a, "MX.1", bsuid="MX.1", phone="56911112222")
    two = await _add(a, "56911112222")
    assert await _find(a, phone="56911112222") == min(one, two)


async def test_nothing_is_rewritten(tenants) -> None:
    a = tenants["a"]
    cid = await _add(a, BSUID, bsuid=BSUID, phone=MX_521)
    await _find(a, phone="+52 55 1234 5678")
    c = await _get(a, cid)
    assert (c.identifier, c.bsuid, c.phone) == (BSUID, BSUID, MX_521)


async def test_none_when_nobody_matches(tenants) -> None:
    a = tenants["a"]
    await _add(a, "525512345678", phone="525512345678")
    assert await _find(a, phone="525512345679") is None  # otro número
    assert await _find(a, phone="5512345678") is None  # sin el 52 no es el mismo
    assert await _find(a, phone="123") is None  # no es un teléfono
    assert await _find(a) is None
    assert await _find(a, bsuid="MX.404", identifier="nadie") is None


async def test_other_countries_have_no_equivalent_forms(tenants) -> None:
    a = tenants["a"]
    await _add(a, "5491112345678", phone="5491112345678")
    assert await _find(a, phone="+54 11 1234 5678") is None


async def test_another_clients_contact_is_never_found(tenants) -> None:
    b = await _add(tenants["b"], BSUID, bsuid=BSUID, phone=MX_521)
    assert b is not None
    a = tenants["a"]
    assert await _find(a, bsuid=BSUID) is None
    assert await _find(a, phone="+52 55 1234 5678") is None
    assert await _find(a, identifier=BSUID) is None


# ── attach_phone ────────────────────────────────────────────────────────────


async def _attach(tid: uuid.UUID, cid: uuid.UUID, phone: str | None, by: str) -> bool:
    async with scoped(tid) as s:
        c = await s.get(Customer, cid)
        assert c is not None
        return await attach_phone(s, c, phone, by=by)  # type: ignore[arg-type]


async def test_a_free_phone_is_saved_with_who_and_when(tenants) -> None:
    a = tenants["a"]
    gali = await _add(a, IG_ID, name="Gali", preferences={"name_by": "person"})
    before = datetime.now(UTC)
    assert await _attach(a, gali, "+52 55 1234 5678", "person") is True
    c = await _get(a, gali)
    assert c.phone == "525512345678"
    assert c.identifier == IG_ID  # nunca se reescribe
    assert c.preferences["phone_by"] == "person"
    assert c.preferences["name_by"] == "person"  # lo demás se queda
    at = datetime.fromisoformat(c.preferences["phone_at"])
    assert at.tzinfo is not None and before - timedelta(seconds=5) <= at <= datetime.now(UTC)
    # Y desde ese momento, la regla única lo encuentra por ese teléfono.
    assert await _find(a, phone=MX_521) == gali


async def test_the_agent_is_recorded_as_the_one_who_gave_it(tenants) -> None:
    a = tenants["a"]
    gali = await _add(a, IG_ID)
    assert await _attach(a, gali, "34600111222", "agent") is True
    assert (await _get(a, gali)).preferences["phone_by"] == "agent"


@pytest.mark.parametrize(
    "holder",
    [
        {"identifier": BSUID, "bsuid": BSUID, "phone": MX_521},  # en la columna
        {"identifier": "525512345678"},  # en el identificador, otra forma
        {"identifier": f"+{MX_521}"},  # en el identificador, con +
    ],
)
async def test_a_phone_of_another_contact_is_kept_off(tenants, holder) -> None:
    a = tenants["a"]
    gali = await _add(a, IG_ID, age_days=30)
    other = await _add(a, **holder)
    assert await _attach(a, gali, "+52 55 1234 5678", "person") is False
    c = await _get(a, gali)
    assert c.phone is None and "phone_by" not in c.preferences
    # El número sigue llevando a quien lo tenía.
    assert await _find(a, phone=MX_521) == other


async def test_a_younger_duplicate_still_holds_the_phone(tenants) -> None:
    """El contacto mismo coincide por su identificador y es el más antiguo; aun
    así, si otro contacto tiene el número, no se le guarda."""
    a = tenants["a"]
    legacy = await _add(a, "56911112222", age_days=30)
    await _add(a, "MX.3", bsuid="MX.3", phone="56911112222")
    assert await _attach(a, legacy, "56911112222", "person") is False
    assert (await _get(a, legacy)).phone is None


async def test_a_contact_matching_only_itself_gets_it(tenants) -> None:
    a = tenants["a"]
    legacy = await _add(a, "56911112222")
    assert await _attach(a, legacy, "+56 9 1111 2222", "person") is True
    assert (await _get(a, legacy)).phone == "56911112222"


async def test_a_contact_with_a_phone_keeps_it(tenants) -> None:
    a = tenants["a"]
    ana = await _add(a, BSUID, bsuid=BSUID, phone="56911112222")
    assert await _attach(a, ana, "34600111222", "person") is False
    c = await _get(a, ana)
    assert c.phone == "56911112222" and "phone_by" not in c.preferences


@pytest.mark.parametrize(
    "who",
    [
        {"identifier": BSUID, "bsuid": BSUID},  # en la columna
        {"identifier": "MX.100000000000000002"},  # solo en el identificador (de antes)
    ],
)
async def test_a_bsuid_contact_never_gets_a_typed_phone(tenants, who) -> None:
    """/cso final: el envío le escribe por su BSUID; con un ``phone`` escrito le
    mandaría todas sus respuestas a ese número. El escrito queda solo en la cita."""
    a = tenants["a"]
    bea = await _add(a, **who)
    for by in ("person", "agent"):
        assert await _attach(a, bea, "+34 600 111 222", by) is False
    c = await _get(a, bea)
    assert c.phone is None and "phone_by" not in c.preferences
    assert await _find(a, phone="34600111222") is None


async def test_not_a_phone_is_not_saved(tenants) -> None:
    a = tenants["a"]
    gali = await _add(a, IG_ID)
    assert await _attach(a, gali, "123", "person") is False
    assert await _attach(a, gali, None, "person") is False
    assert (await _get(a, gali)).phone is None


async def test_another_clients_contact_does_not_hold_the_phone(tenants) -> None:
    await _add(tenants["b"], BSUID, bsuid=BSUID, phone=MX_521)
    a = tenants["a"]
    gali = await _add(a, IG_ID)
    assert await _attach(a, gali, MX_521, "person") is True
