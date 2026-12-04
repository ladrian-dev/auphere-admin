"""Spec 087 T006 — la migración 0246 con las filas que ya hay en producción.

Producción tiene tickets de F4 (abiertos por el Companion) y el paso de
migración del despliegue bloquea: una migración que solo se prueba con tablas
vacías puede caerse justo ahí. Esta prueba baja a 0245, siembra tickets y
eventos con la forma de F4, sube a 0246 y comprueba la traducción (11.3); luego
baja otra vez y comprueba que vuelve la forma de F4.

Corre en su propio proceso de Alembic, como ``test_migration_agents.py``, y
deja la base en head pase lo que pase.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TEST_DB_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_API = Path(__file__).resolve().parents[2]
_BEFORE = "0245_schedules"
_AFTER = "0246_support_tickets_v2"


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "alembic", *args], cwd=_API, capture_output=True, text=True, check=False
    )


@pytest.fixture
def at_head_afterwards() -> Any:
    yield
    _alembic("upgrade", "head")


async def _exec(sql: str, **params: Any) -> list[Any]:
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def _seed_f4(partner_id: uuid.UUID, ref: str, category: str, status: str, need: str) -> None:
    ticket_id = uuid.uuid4()
    await _exec(
        "INSERT INTO tickets (id, partner_id, ticket_ref, category, topic, sla, status, "
        "need, checked, opened_by, updated_at) VALUES (:id, :p, :r, :c, 'platform.x', "
        "'next_business_day', :s, :n, '[]'::jsonb, 'companion:u1', "
        "'2026-09-01T10:00:00+00')",
        id=str(ticket_id),
        p=str(partner_id),
        r=ref,
        c=category,
        s=status,
        n=need,
    )
    await _exec(
        "INSERT INTO ticket_events (ticket_id, partner_id, kind, to_status, actor) "
        "VALUES (:t, :p, 'open', 'open', 'companion:u1')",
        t=str(ticket_id),
        p=str(partner_id),
    )
    if status != "open":
        await _exec(
            "INSERT INTO ticket_events (ticket_id, partner_id, kind, from_status, "
            "to_status, actor) VALUES (:t, :p, 'status', 'open', :s, 'admin:abcd1234')",
            t=str(ticket_id),
            p=str(partner_id),
            s=status,
        )


async def test_f4_rows_survive_the_migration_translated(db_session, at_head_afterwards) -> None:
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr

    partner = uuid.uuid4()
    slug = f"mig087-{partner.hex[:8]}"
    await _exec(
        "INSERT INTO partners (id, name, slug, status, console_enabled) "
        "VALUES (:id, :n, :s, 'active', true)",
        id=str(partner),
        n=slug,
        s=slug,
    )
    tag = partner.hex[:6]
    await _seed_f4(partner, f"AU-M{tag}-1", "help", "open", "El agente no responde\ny más")
    await _seed_f4(partner, f"AU-M{tag}-2", "capability", "pending", "Conectar Shopify")
    await _seed_f4(partner, f"AU-M{tag}-3", "help", "closed", "x" * 200)

    up = _alembic("upgrade", _AFTER)
    assert up.returncode == 0, up.stderr

    rows = {
        r[0]: r[1:]
        for r in await _exec(
            "SELECT ticket_ref, kind, status, title, body, source, partner_visible, "
            "closed_at IS NOT NULL, status_changed_at, last_activity_at "
            "FROM tickets WHERE partner_id = :p",
            p=str(partner),
        )
    }
    one, two, three = rows[f"AU-M{tag}-1"], rows[f"AU-M{tag}-2"], rows[f"AU-M{tag}-3"]
    assert one[:6] == (
        "question",
        "new",
        "El agente no responde",
        "El agente no responde\ny más",
        "companion",
        True,
    )
    assert one[6] is False
    assert two[:2] == ("idea", "under_review")
    assert three[:2] == ("question", "closed") and three[6] is True
    assert len(three[2]) == 120
    assert one[7].isoformat().startswith("2026-09-01") and one[8].isoformat().startswith(
        "2026-09-01"
    )

    statuses = {
        r[0]
        for r in await _exec(
            "SELECT DISTINCT coalesce(from_status, '-') || '>' || coalesce(to_status, '-') "
            "FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id WHERE t.partner_id = :p",
            p=str(partner),
        )
    }
    assert statuses == {"->new", "new>under_review", "new>closed"}

    default = await _exec(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_name = 'tickets' AND column_name = 'status'"
    )
    assert "new" in str(default[0][0])

    back = _alembic("downgrade", _BEFORE)
    assert back.returncode == 0, back.stderr
    f4 = {
        r[0]: r[1:]
        for r in await _exec(
            "SELECT ticket_ref, category, status FROM tickets WHERE partner_id = :p",
            p=str(partner),
        )
    }
    assert f4[f"AU-M{tag}-1"] == ("help", "open")
    assert f4[f"AU-M{tag}-2"] == ("capability", "pending")
    assert f4[f"AU-M{tag}-3"] == ("help", "closed")
