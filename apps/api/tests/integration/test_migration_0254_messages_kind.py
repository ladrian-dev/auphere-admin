"""Spec 102, T003: la 0254 guarda el tipo de cada entrante y por qué no tuvo respuesta.

- ``messages`` gana ``kind``, ``details``, ``edited_at``, ``previous_content``,
  ``deleted_at`` y ``no_reply_reason``, con dos CHECK de lista cerrada.
- ``conversations`` gana ``discard_streak`` (0 por defecto, nunca negativo).
- Las listas de Python (``MESSAGE_KINDS``, ``NO_REPLY_REASONS`` y la del adaptador,
  ``STORED_KINDS``) dicen lo mismo que los CHECK.
- La bajada quita todo. Corre en su propio proceso de Alembic y deja la base en
  head pase lo que pase.
"""

from __future__ import annotations

import re
import subprocess
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import sqlalchemy as sa
from nexus_channels.base import InboundMessageKind
from nexus_channels.message_kinds import STORED_KINDS, stored_kind
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from nexus_api.db.models.conversation import MESSAGE_KINDS, NO_REPLY_REASONS
from tests.conftest import _TRUNCATE_TABLES, TEST_DB_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_API = Path(__file__).resolve().parents[2]
_BEFORE = "0253_retire_send_location"
_MESSAGE_COLUMNS = {
    "kind",
    "details",
    "edited_at",
    "previous_content",
    "deleted_at",
    "no_reply_reason",
}


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "alembic", *args], cwd=_API, capture_output=True, text=True, check=False
    )


async def _exec(sql: str, **params: Any) -> list[Any]:
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def at_head_afterwards() -> AsyncIterator[None]:
    yield
    _alembic("upgrade", "head")
    await _exec("TRUNCATE TABLE " + ", ".join(_TRUNCATE_TABLES) + " RESTART IDENTITY CASCADE")


async def _conversation() -> tuple[uuid.UUID, uuid.UUID]:
    tid, ch, cu, cid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _exec(
        "INSERT INTO tenants (id, name, slug, plan, status) VALUES (:i, 'T', :s, 'pro', 'active')",
        i=tid,
        s=f"m254-{tid.hex[:10]}",
    )
    await _exec(
        "INSERT INTO channels (id, tenant_id, type, provider, provider_identifier, config, status) "
        "VALUES (:i, :t, 'whatsapp', 'meta', :p, '{}'::jsonb, 'active')",
        i=ch,
        t=tid,
        p=f"wa-{ch.hex[:8]}",
    )
    await _exec(
        "INSERT INTO customers (id, tenant_id, identifier, preferences) "
        "VALUES (:i, :t, :n, '{}'::jsonb)",
        i=cu,
        t=tid,
        n=f"569{cu.int % 10**8:08d}",
    )
    await _exec(
        "INSERT INTO conversations (id, tenant_id, channel_id, customer_id, status) "
        "VALUES (:i, :t, :ch, :cu, 'open')",
        i=cid,
        t=tid,
        ch=ch,
        cu=cu,
    )
    return tid, cid


async def _message(tid: uuid.UUID, cid: uuid.UUID, **cols: Any) -> None:
    names = ", ".join(cols)
    values = ", ".join(f"CAST(:{k} AS jsonb)" if k == "details" else f":{k}" for k in cols)
    extra = f", {names}" if cols else ""
    extra_values = f", {values}" if cols else ""
    await _exec(
        "INSERT INTO messages (id, tenant_id, conversation_id, direction, status, content, "
        f"tool_calls{extra}) VALUES (:id, :t, :c, 'inbound', 'sent', 'hola', '[]'::jsonb"
        f"{extra_values})",
        id=uuid.uuid4(),
        t=tid,
        c=cid,
        **cols,
    )


async def _check_codes(name: str) -> set[str]:
    (row,) = await _exec(
        # ``messages`` is partitioned: one row per partition, all the same.
        "SELECT DISTINCT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n",
        n=name,
    )
    return set(re.findall(r"'([a-z_]+)'::", row[0]))


async def _columns(table: str) -> set[str]:
    rows = await _exec(
        "SELECT column_name FROM information_schema.columns WHERE table_name = :t", t=table
    )
    return {r[0] for r in rows}


async def test_the_columns_are_there_and_old_rows_stay_null(at_head_afterwards: Any) -> None:
    assert await _columns("messages") >= _MESSAGE_COLUMNS
    tid, cid = await _conversation()
    await _message(tid, cid)
    (row,) = await _exec(
        "SELECT kind, details, no_reply_reason, deleted_at FROM messages WHERE conversation_id = :c",
        c=cid,
    )
    assert tuple(row) == (None, None, None, None)
    (streak,) = await _exec("SELECT discard_streak FROM conversations WHERE id = :c", c=cid)
    assert streak[0] == 0


async def test_the_checks_take_the_list_and_refuse_an_invented_one(
    at_head_afterwards: Any,
) -> None:
    tid, cid = await _conversation()
    await _message(tid, cid, kind="location", details='{"lat": 1.0, "lon": 2.0}')
    await _message(tid, cid, kind="edit", no_reply_reason="edit")
    with pytest.raises(IntegrityError, match="ck_messages_kind"):
        await _message(tid, cid, kind="hologram")
    with pytest.raises(IntegrityError, match="ck_messages_no_reply_reason"):
        await _message(tid, cid, no_reply_reason="tired")
    with pytest.raises(IntegrityError, match="ck_conversations_discard_streak"):
        await _exec("UPDATE conversations SET discard_streak = -1 WHERE id = :c", c=cid)


async def test_the_checks_and_python_say_the_same_lists(at_head_afterwards: Any) -> None:
    kinds = await _check_codes("ck_messages_kind")
    assert kinds == set(MESSAGE_KINDS) == set(STORED_KINDS)
    assert await _check_codes("ck_messages_no_reply_reason") == set(NO_REPLY_REASONS)


async def test_every_wire_kind_is_storable() -> None:
    """Un tipo del adaptador que el CHECK no conoce haría perder el entrante."""
    for kind in InboundMessageKind:
        assert stored_kind(kind.value) in MESSAGE_KINDS


async def test_downgrade_takes_it_all_away(at_head_afterwards: Any) -> None:
    down = _alembic("downgrade", _BEFORE)
    assert down.returncode == 0, down.stderr
    assert not (_MESSAGE_COLUMNS & await _columns("messages"))
    assert "discard_streak" not in await _columns("conversations")

    up = _alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert await _columns("messages") >= _MESSAGE_COLUMNS
