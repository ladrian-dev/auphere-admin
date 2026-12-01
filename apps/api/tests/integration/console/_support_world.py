"""Shared helpers for the spec 087 console and admin tests."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest
import sqlalchemy as sa
from PIL import Image

from nexus_api.core.partner_context import apply_admin_to_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.services.media_storage import InMemoryMediaStorage, set_media_storage


def png(size: tuple[int, int] = (32, 24), colour: tuple[int, int, int] = (10, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def storage() -> Iterator[InMemoryMediaStorage]:
    store = InMemoryMediaStorage()
    set_media_storage(store)
    yield store
    set_media_storage(None)


@pytest.fixture
def mails(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """Every e-mail any code path tries to send. Spec 087 sends none (D6)."""
    sent: list[tuple[str, Any]] = []

    async def _template(*args: Any, **kw: Any) -> bool:
        sent.append(("template", args or kw))
        return True

    async def _localized(*args: Any, **kw: Any) -> bool:
        sent.append(("localized", args or kw))
        return True

    monkeypatch.setattr("nexus_api.services.email.send_template", _template)
    monkeypatch.setattr("nexus_api.services.email.send_localized", _localized)
    return sent


async def upload(
    client: Any,
    headers: dict[str, str],
    data: bytes | None = None,
    name: str = "captura.png",
    content_type: str = "image/png",
) -> Any:
    return await client.post(
        "/console/support/uploads",
        headers=headers,
        files={"file": (name, data if data is not None else png(), content_type)},
    )


async def admin_rows(sql: str, **params: Any) -> list[Any]:
    """Read as the admin policy (sees every partner and the internal tickets)."""
    async with get_sessionmaker()() as session, session.begin():
        await apply_admin_to_session(session)
        return list((await session.execute(sa.text(sql), params)).all())


def console_ticket(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "bug",
        "title": "El agente no lee las fotos de WhatsApp",
        "body": "Desde ayer, cuando un cliente manda una foto el agente contesta que no puede verla.",
        "impact": "not_blocking",
        "client_ref": None,
        "upload_ids": [],
        "context": {
            "path": "/clients/client-a-1",
            "shell": "v2",
            "build": "d48de0c",
            "browser": "Chrome 142 en macOS",
            "viewport": "1440x900",
            "language": "es",
            "timezone": "Europe/Madrid",
            "client_ref": None,
            "failed_request_ids": ["req_7f3a91c2"],
        },
    }
    body.update(over)
    return body


async def seed_ticket(
    partner_id: Any | None,
    *,
    visible: bool = True,
    kind: str = "bug",
    title: str = "Ticket sembrado",
    status: str = "new",
    source: str = "panel",
    response_due_at: Any | None = None,
) -> str:
    """A ticket written straight into the table (admin policy), for states the
    console cannot produce: internal, hidden, or with a given clock."""
    import uuid as _uuid

    ref = f"AU-S{_uuid.uuid4().hex[:8]}"
    async with get_sessionmaker()() as session, session.begin():
        await apply_admin_to_session(session)
        await session.execute(
            sa.text(
                "INSERT INTO tickets (partner_id, ticket_ref, kind, title, body, source, status, "
                "topic, sla, opened_by, partner_visible, response_due_at) VALUES (:p, :r, :k, :t, "
                "'cuerpo sembrado', :s, :st, 'other.seed', 'next_business_day', 'test', :v, :due)"
            ),
            {
                "p": partner_id,
                "r": ref,
                "k": kind,
                "t": title,
                "s": source,
                "st": status,
                "v": visible,
                "due": response_due_at,
            },
        )
    return ref


async def make_operator(
    db_session: Any,
    *,
    role: str = "admin",
    name: str | None = "Laura Pérez",
    disabled: bool = False,
) -> Any:
    """An operator of the panel (spec 079 roles), as plain values."""
    import uuid as _uuid
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from nexus_api.services import operator_identity

    account = await operator_identity.create_account(
        db_session,
        email=f"op-{_uuid.uuid4().hex[:8]}@auphere.test",
        password="operator-password-1",
        display_name=name,
        role=role,  # type: ignore[arg-type]
    )
    if disabled:
        account.disabled_at = datetime.now(UTC)
    await db_session.commit()
    return SimpleNamespace(id=account.id, email=account.email, name=name, role=role)
