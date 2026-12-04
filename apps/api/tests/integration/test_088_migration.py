"""Spec 088 T010 — la migración 0248: un solo partner por cliente y con qué
partner se registró cada pago.

- Un disparador sobre ``partner_tenants`` impide que un cliente quede vinculado
  a dos partners distintos (2.3, 1.4), por ``INSERT`` y por ``UPDATE OF
  partner_id, tenant_id``, con un ``pg_advisory_xact_lock`` por cliente para que
  dos altas a la vez no pasen las dos.
- ``tenant_payments.partner_id`` guarda con qué partner se registró un pago
  (5.4). El relleno (T098, LOW 3 de ``/cso``) pone el partner que recibió el
  abono, el de su asiento en ``usage_ledger`` (``tenant_payment:{id}``); sin
  asiento, el del vínculo más antiguo del cliente; si no, ``NULL``.

Las pruebas del relleno bajan a 0247, siembran y vuelven a subir en su propio
proceso de Alembic, como ``test_087_migration_f4_rows.py``, y dejan la base en
head pase lo que pase. Alembic corre aquí como superusuario y no ve la RLS
forzada del libro: otra prueba ejecuta el SQL del relleno con el rol que imita
el usuario de Aurora (``test_088_move_as_production_role.py``).
"""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import time
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from tests.conftest import TEST_DB_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_API = Path(__file__).resolve().parents[2]
_BEFORE = "0247_amigable_cobro_v2"
_AFTER = "0248_client_partner_move"
_ONE_PARTNER = "uq_partner_tenants_one_partner"
_SAME_PARTNER = "uq_partner_tenants_partner_tenant"


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "alembic", *args], cwd=_API, capture_output=True, text=True, check=False
    )


@pytest.fixture
def at_head_afterwards() -> Any:
    yield
    _alembic("upgrade", "head")


def _violation(exc: IntegrityError) -> tuple[str | None, str | None]:
    """``(sqlstate, constraint)`` of the asyncpg error behind SQLAlchemy's."""
    cause = exc.orig.__cause__ if exc.orig is not None else None
    return getattr(cause, "sqlstate", None), getattr(cause, "constraint_name", None)


async def _partner(conn: AsyncConnection) -> uuid.UUID:
    pid = uuid.uuid4()
    name = f"p088-{pid.hex[:10]}"
    await conn.execute(
        sa.text("INSERT INTO partners (id, name, slug) VALUES (:id, :n, :n)"),
        {"id": pid, "n": name},
    )
    return pid


async def _client(conn: AsyncConnection, partner_id: uuid.UUID | None = None) -> uuid.UUID:
    tid = uuid.uuid4()
    name = f"t088-{tid.hex[:10]}"
    await conn.execute(
        sa.text("INSERT INTO tenants (id, name, slug, partner_id) VALUES (:id, :n, :n, :p)"),
        {"id": tid, "n": name, "p": partner_id},
    )
    return tid


async def _link(
    conn: AsyncConnection,
    partner_id: uuid.UUID,
    tenant_id: uuid.UUID,
    ref: str,
    created_at: datetime | None = None,
) -> None:
    await conn.execute(
        sa.text(
            "INSERT INTO partner_tenants (partner_id, external_client_ref, tenant_id, created_at) "
            "VALUES (:p, :r, :t, coalesce(CAST(:c AS timestamptz), now()))"
        ),
        {"p": partner_id, "r": ref, "t": tenant_id, "c": created_at},
    )


async def _legacy_link(
    conn: AsyncConnection, partner_id: uuid.UUID, tenant_id: uuid.UUID, ref: str
) -> None:
    """A second partner's link as it may exist from before 0248: skipping the trigger."""
    await conn.execute(sa.text("SET LOCAL session_replication_role = replica"))
    await _link(conn, partner_id, tenant_id, ref)
    await conn.execute(sa.text("SET LOCAL session_replication_role = origin"))


async def _links(conn: AsyncConnection, tenant_id: uuid.UUID) -> set[tuple[uuid.UUID, str]]:
    rows = await conn.execute(
        sa.text("SELECT partner_id, external_client_ref FROM partner_tenants WHERE tenant_id = :t"),
        {"t": tenant_id},
    )
    return {(r[0], r[1]) for r in rows}


# ── Un solo partner por cliente ──────────────────────────────────────────────


async def test_a_second_partner_for_the_same_client_is_a_unique_violation(
    db_session: Any, test_engine: Any
) -> None:
    async with test_engine.begin() as conn:
        a, b = await _partner(conn), await _partner(conn)
        t = await _client(conn, a)
        await _link(conn, a, t, "r-a")

    with pytest.raises(IntegrityError) as caught:
        async with test_engine.begin() as conn:
            await _link(conn, b, t, "r-b")
    assert _violation(caught.value) == ("23505", _ONE_PARTNER)

    async with test_engine.connect() as conn:
        assert await _links(conn, t) == {(a, "r-a")}


async def test_an_update_cannot_hand_a_client_a_second_partner(
    db_session: Any, test_engine: Any
) -> None:
    """``UPDATE OF tenant_id``: B's link moved onto A's client. ``UPDATE OF
    partner_id``: a legacy duplicate moved to a third partner while A's link stays."""
    async with test_engine.begin() as conn:
        a, b, c = await _partner(conn), await _partner(conn), await _partner(conn)
        t, u = await _client(conn, a), await _client(conn, b)
        await _link(conn, a, t, "r-a")
        await _link(conn, b, u, "r-b")

    with pytest.raises(IntegrityError) as caught:
        async with test_engine.begin() as conn:
            await conn.execute(
                sa.text("UPDATE partner_tenants SET tenant_id = :t WHERE partner_id = :b"),
                {"t": t, "b": b},
            )
    assert _violation(caught.value) == ("23505", _ONE_PARTNER)

    async with test_engine.begin() as conn:
        await _legacy_link(conn, b, t, "r-b-dup")
    with pytest.raises(IntegrityError) as caught:
        async with test_engine.begin() as conn:
            await conn.execute(
                sa.text(
                    "UPDATE partner_tenants SET partner_id = :c "
                    "WHERE partner_id = :b AND external_client_ref = 'r-b-dup'"
                ),
                {"c": c, "b": b},
            )
    assert _violation(caught.value) == ("23505", _ONE_PARTNER)


async def test_the_same_partner_with_another_ref_keeps_its_own_constraint(
    db_session: Any, test_engine: Any
) -> None:
    async with test_engine.begin() as conn:
        a = await _partner(conn)
        t = await _client(conn, a)
        await _link(conn, a, t, "r-1")

    with pytest.raises(IntegrityError) as caught:
        async with test_engine.begin() as conn:
            await _link(conn, a, t, "r-2")
    assert _violation(caught.value) == ("23505", _SAME_PARTNER)


async def test_updating_the_row_itself_passes(db_session: Any, test_engine: Any) -> None:
    """The row being updated does not count against itself: a new reference, and
    the only link of a client passing to another partner (what the move runs)."""
    async with test_engine.begin() as conn:
        a, b = await _partner(conn), await _partner(conn)
        t = await _client(conn, a)
        await _link(conn, a, t, "r-1")

    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text(
                "UPDATE partner_tenants SET partner_id = :a, external_client_ref = 'r-2' "
                "WHERE tenant_id = :t"
            ),
            {"a": a, "t": t},
        )
    async with test_engine.begin() as conn:
        await conn.execute(
            sa.text(
                "UPDATE partner_tenants SET partner_id = :b, external_client_ref = 'r-3' "
                "WHERE tenant_id = :t"
            ),
            {"b": b, "t": t},
        )
    async with test_engine.connect() as conn:
        assert await _links(conn, t) == {(b, "r-3")}


async def _waiting_advisory_locks(engine: Any) -> int:
    async with engine.connect() as conn:
        found = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND NOT granted AND database = "
                "(SELECT oid FROM pg_database WHERE datname = current_database())"
            )
        )
    return int(found or 0)


async def test_two_connections_linking_one_client_to_two_partners_one_wins(
    db_session: Any, test_engine: Any
) -> None:
    """The second waits on the client's advisory lock, sees the first one's link
    once it commits, and fails. Without the lock both would pass."""
    async with test_engine.begin() as conn:
        a, b = await _partner(conn), await _partner(conn)
        t = await _client(conn)

    first = await test_engine.connect()
    second = await test_engine.connect()
    racing: asyncio.Task[None] | None = None
    try:
        await first.begin()
        await _link(first, a, t, "r-a")
        await second.begin()
        racing = asyncio.create_task(_link(second, b, t, "r-b"))

        waiting = 0
        for _ in range(50):
            if racing.done():
                break
            waiting = await _waiting_advisory_locks(test_engine)
            if waiting:
                break
            await asyncio.sleep(0.1)
        assert not racing.done(), "the second link went through without waiting"
        assert waiting == 1

        await first.commit()
        with pytest.raises(IntegrityError) as caught:
            await racing
        assert _violation(caught.value) == ("23505", _ONE_PARTNER)
        await second.rollback()
    finally:
        if racing is not None and not racing.done():
            racing.cancel()
            await asyncio.gather(racing, return_exceptions=True)
        await first.close()
        await second.close()

    async with test_engine.connect() as conn:
        assert await _links(conn, t) == {(a, "r-a")}


# ── Con qué partner se registró un pago ──────────────────────────────────────


async def test_tenant_payments_partner_id_is_a_nullable_fk_that_sets_null(
    db_session: Any, test_engine: Any
) -> None:
    async with test_engine.connect() as conn:
        column = (
            await conn.execute(
                sa.text(
                    "SELECT data_type, is_nullable FROM information_schema.columns "
                    "WHERE table_name = 'tenant_payments' AND column_name = 'partner_id'"
                )
            )
        ).one_or_none()
        fk = (
            await conn.execute(
                sa.text(
                    "SELECT confrelid::regclass::text, confdeltype::text FROM pg_constraint c "
                    "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey) "
                    "WHERE c.conrelid = 'tenant_payments'::regclass AND c.contype = 'f' "
                    "AND a.attname = 'partner_id'"
                )
            )
        ).all()
    assert column is not None and tuple(column) == ("uuid", "YES")
    assert [tuple(r) for r in fk] == [("partners", "n")]

    async with test_engine.begin() as conn:
        p = await _partner(conn)
        t = await _client(conn)
        await conn.execute(
            sa.text(
                "INSERT INTO tenant_payments (tenant_id, partner_id, period_year, period_month, "
                "amount_cents, method, paid_on, recorded_by) "
                "VALUES (:t, :p, 2026, 11, 5000, 'transfer', DATE '2026-11-03', 'test')"
            ),
            {"t": t, "p": p},
        )
        await conn.execute(sa.text("DELETE FROM partners WHERE id = :p"), {"p": p})
        left = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM tenant_payments WHERE tenant_id = :t AND partner_id IS NULL"
            ),
            {"t": t},
        )
    assert left == 1


async def _exec(sql: str, **params: Any) -> list[Any]:
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def _seed_payment(tenant_id: uuid.UUID, month: int = 10) -> uuid.UUID:
    [(payment_id,)] = await _exec(
        "INSERT INTO tenant_payments (tenant_id, period_year, period_month, amount_cents, "
        "method, paid_on, recorded_by) VALUES (:t, 2026, :m, 5000, 'transfer', :d, 'test') "
        "RETURNING id",
        t=tenant_id,
        m=month,
        d=date(2026, month, 5),
    )
    assert isinstance(payment_id, uuid.UUID)
    return payment_id


async def _seed_credit(partner_id: uuid.UUID, payment_id: uuid.UUID) -> None:
    """The entry ``credit_payment`` writes (``add_purchased``): the partner that
    received the payment's money, keyed ``manual_payments.credit_key``, without
    a client."""
    from nexus_api.services.manual_payments import credit_key

    await _exec(
        "INSERT INTO usage_ledger (partner_id, tenant_id, qty, bucket, kind, idempotency_key) "
        "VALUES (:p, NULL, 5000, 'purchased', 'credit_manual', :k)",
        p=partner_id,
        k=credit_key(payment_id),
    )


def _migration() -> ModuleType:
    """The 0248 module, for the backfill's SQL."""
    path = _API / "alembic" / "versions" / f"{_AFTER}.py"
    spec = importlib.util.spec_from_file_location("migration_0248", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_backfill_names_the_oldest_link_or_null(
    db_session: Any, at_head_afterwards: Any
) -> None:
    """At 0247 a client may have links to two partners: the upgrade tolerates it
    (it does not look at what exists) and the payment takes the oldest link
    (``ORDER BY created_at, partner_id``). A direct client, or one with only
    ``tenants.partner_id``, gets ``NULL`` — the rule ``partner_of`` recorded with."""
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr

    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            a, b = await _partner(conn), await _partner(conn)
            low, high = sorted([await _partner(conn), await _partner(conn)])
            direct = await _client(conn)
            no_link = await _client(conn, a)
            one = await _client(conn, a)
            two = await _client(conn, a)
            tie = await _client(conn, high)
            await _link(conn, a, one, "one")
            await _link(conn, a, two, "two-a", datetime(2026, 2, 1, tzinfo=UTC))
            await _link(conn, b, two, "two-b", datetime(2026, 1, 1, tzinfo=UTC))
            same = datetime(2026, 3, 1, tzinfo=UTC)
            await _link(conn, high, tie, "tie-high", same)
            await _link(conn, low, tie, "tie-low", same)
    finally:
        await engine.dispose()
    for tenant in (direct, no_link, one, two, tie):
        await _seed_payment(tenant)

    up = _alembic("upgrade", _AFTER)
    assert up.returncode == 0, up.stderr

    rows = dict(
        (r[0], r[1])
        for r in await _exec(
            "SELECT tenant_id, partner_id FROM tenant_payments WHERE tenant_id = ANY (:ts)",
            ts=[direct, no_link, one, two, tie],
        )
    )
    assert rows == {direct: None, no_link: None, one: a, two: b, tie: low}

    back = _alembic("downgrade", _BEFORE)
    assert back.returncode == 0, back.stderr
    gone = await _exec(
        "SELECT "
        "(SELECT count(*) FROM information_schema.columns "
        " WHERE table_name = 'tenant_payments' AND column_name = 'partner_id'), "
        "(SELECT count(*) FROM pg_trigger WHERE tgrelid = 'partner_tenants'::regclass "
        " AND NOT tgisinternal), "
        "(SELECT count(*) FROM pg_proc WHERE proname = 'partner_tenants_one_partner')"
    )
    assert tuple(gone[0]) == (0, 0, 0)


async def test_the_backfill_takes_the_partner_the_ledger_credited(
    db_session: Any, at_head_afterwards: Any
) -> None:
    """T098 (LOW 3 de ``/cso``): before 0248 the credit went to whichever link
    ``LIMIT 1`` returned, unordered. A client linked to A (oldest) and B whose
    payment was credited to B keeps B: voiding it takes the money back from the
    partner that got it. A payment without an entry falls back to the oldest
    link, A."""
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr

    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            a, b = await _partner(conn), await _partner(conn)
            two = await _client(conn, a)
            await _link(conn, a, two, "two-a", datetime(2026, 1, 1, tzinfo=UTC))
            await _link(conn, b, two, "two-b", datetime(2026, 2, 1, tzinfo=UTC))
    finally:
        await engine.dispose()
    credited = await _seed_payment(two)
    uncredited = await _seed_payment(two, month=11)
    await _seed_credit(b, credited)

    up = _alembic("upgrade", _AFTER)
    assert up.returncode == 0, up.stderr

    rows = dict(
        (r[0], r[1])
        for r in await _exec(
            "SELECT id, partner_id FROM tenant_payments WHERE id = ANY (:ids)",
            ids=[credited, uncredited],
        )
    )
    assert rows == {credited: b, uncredited: a}


async def test_the_upgrade_gives_up_on_a_busy_table_instead_of_queueing(
    db_session: Any, at_head_afterwards: Any
) -> None:
    """Despliegue (revisión del 2026-12-04): la 0248 cambia ``tenant_payments``
    (``ACCESS EXCLUSIVE``) y pone un disparador en ``partner_tenants``. Detrás de
    una transacción larga, sin ``lock_timeout`` se quedaría en cola, y todo lo que
    llegara detrás (altas, cobros) esperaría con ella. Con ``lock_timeout`` se
    rinde en unos 10 s y el paso de migración se reintenta."""
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr

    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.connect() as holder:
            await holder.execute(sa.text("LOCK TABLE tenant_payments IN ACCESS SHARE MODE"))
            started = time.monotonic()
            try:
                up = await asyncio.to_thread(
                    subprocess.run,
                    ["uv", "run", "alembic", "upgrade", _AFTER],
                    cwd=_API,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=45,
                )
            except subprocess.TimeoutExpired:
                pytest.fail("the upgrade queued behind the lock instead of giving up")
            elapsed = time.monotonic() - started
            await holder.rollback()
    finally:
        await engine.dispose()

    assert up.returncode != 0
    assert "lock timeout" in up.stderr.lower(), up.stderr[-2000:]
    assert elapsed < 30
    again = _alembic("upgrade", _AFTER)
    assert again.returncode == 0, again.stderr
