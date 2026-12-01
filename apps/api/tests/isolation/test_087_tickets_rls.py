"""Spec 087 (garantía 1): la base decide qué ticket alcanza un partner.

Un partner solo alcanza los tickets **suyos y visibles**; lo que cuelga de un
ticket (mensajes, adjuntos, eventos, lecturas) hereda esa visibilidad por el
padre; las notas internas no las alcanza nunca nadie con el GUC de un partner;
y una imagen en espera es de su partner.

Dev y CI se conectan como superusuario, que salta incluso FORCE: por eso cada
lectura de partner baja a ``nexus_app`` con ``SET ROLE``, como ``test_24``.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from nexus_api.db.base import get_sessionmaker

pytestmark = pytest.mark.asyncio

_CHILDREN = ("ticket_messages", "ticket_attachments", "ticket_events", "ticket_reads")


async def _as_partner(session, partner_id: uuid.UUID | None) -> None:
    await session.execute(
        sa.text("SELECT set_config('app.partner_id', :p, false)"),
        {"p": "" if partner_id is None else str(partner_id)},
    )
    await session.execute(sa.text("SELECT set_config('app.is_admin', '', false)"))
    await session.execute(sa.text("SET ROLE nexus_app"))


async def _seed_partner(session, partner_id: uuid.UUID) -> None:
    slug = f"t087-{partner_id.hex[:10]}"
    await session.execute(
        sa.text(
            "INSERT INTO partners (id, name, slug, status, console_enabled) "
            "VALUES (:id, :n, :s, 'active', true) ON CONFLICT (id) DO NOTHING"
        ),
        {"id": str(partner_id), "n": slug, "s": slug},
    )


async def _seed_ticket(
    session, partner_id: uuid.UUID | None, *, visible: bool, label: str
) -> uuid.UUID:
    """A ticket with one of everything hanging from it."""
    ticket_id, message_id = uuid.uuid4(), uuid.uuid4()
    ref = f"AU-T087-{ticket_id.hex[:8]}"
    await session.execute(
        sa.text(
            "INSERT INTO tickets (id, partner_id, ticket_ref, kind, title, body, source, "
            "status, topic, sla, opened_by, partner_visible) "
            "VALUES (:id, :p, :r, 'bug', :t, 'cuerpo', 'console', 'new', 'other.console', "
            "'next_business_day', 'test', :v)"
        ),
        {
            "id": str(ticket_id),
            "p": str(partner_id) if partner_id else None,
            "r": ref,
            "t": label,
            "v": visible,
        },
    )
    await session.execute(
        sa.text(
            "INSERT INTO ticket_messages (id, ticket_id, author_kind, author_actor, "
            "author_name, body) VALUES (:id, :t, 'operator', 'operator:x@auphere.com', "
            "'Laura de Auphere', :b)"
        ),
        {"id": str(message_id), "t": str(ticket_id), "b": f"respuesta {label}"},
    )
    await session.execute(
        sa.text(
            "INSERT INTO ticket_attachments (ticket_id, message_id, storage_key, "
            "content_type, size_bytes, width, height, filename) "
            "VALUES (:t, :m, :k, 'image/png', 10, 1, 1, 'a.png')"
        ),
        {"t": str(ticket_id), "m": str(message_id), "k": f"support/test/{uuid.uuid4()}.png"},
    )
    await session.execute(
        sa.text(
            "INSERT INTO ticket_events (ticket_id, partner_id, kind, to_status, actor) "
            "VALUES (:t, :p, 'open', 'new', 'test')"
        ),
        {"t": str(ticket_id), "p": str(partner_id) if partner_id else None},
    )
    await session.execute(
        sa.text(
            "INSERT INTO ticket_reads (ticket_id, reader, last_read_at) "
            "VALUES (:t, 'console:user-a', now())"
        ),
        {"t": str(ticket_id)},
    )
    await session.execute(
        sa.text(
            "INSERT INTO ticket_internal_notes (ticket_id, author_actor, author_name, body) "
            "VALUES (:t, 'operator:x@auphere.com', 'Laura', :b)"
        ),
        {"t": str(ticket_id), "b": f"nota {label}"},
    )
    return ticket_id


async def _seed_upload(session, partner_id: uuid.UUID) -> uuid.UUID:
    upload_id = uuid.uuid4()
    await session.execute(
        sa.text(
            "INSERT INTO ticket_uploads (id, partner_id, uploaded_by, storage_key, "
            "content_type, size_bytes, width, height, filename) "
            "VALUES (:id, :p, 'console:user', :k, 'image/png', 10, 1, 1, 'a.png')"
        ),
        {"id": str(upload_id), "p": str(partner_id), "k": f"support/{partner_id}/{upload_id}.png"},
    )
    return upload_id


@pytest.fixture
async def world(db_session):
    a, b = uuid.uuid4(), uuid.uuid4()
    async with get_sessionmaker()() as session:
        await _seed_partner(session, a)
        await _seed_partner(session, b)
        ids = {
            "a_visible": await _seed_ticket(session, a, visible=True, label="a-visible"),
            "a_hidden": await _seed_ticket(session, a, visible=False, label="a-hidden"),
            "internal": await _seed_ticket(session, None, visible=False, label="internal"),
            "b_visible": await _seed_ticket(session, b, visible=True, label="b-visible"),
            "upload_a": await _seed_upload(session, a),
            "upload_b": await _seed_upload(session, b),
        }
        await session.commit()
    return {"a": a, "b": b, **ids}


async def test_partner_reaches_only_its_visible_ticket_and_what_hangs_from_it(world) -> None:
    async with get_sessionmaker()() as session:
        await _as_partner(session, world["a"])
        tickets = (await session.execute(sa.text("SELECT id FROM tickets"))).scalars().all()
        assert tickets == [world["a_visible"]]
        for table in _CHILDREN:
            owners = set(
                (await session.execute(sa.text(f"SELECT ticket_id FROM {table}"))).scalars().all()
            )
            assert owners == {world["a_visible"]}, table


async def test_internal_notes_are_never_reachable_with_a_partner_guc(world) -> None:
    for partner in (world["a"], world["b"], None):
        async with get_sessionmaker()() as session:
            await _as_partner(session, partner)
            count = await session.scalar(sa.text("SELECT count(*) FROM ticket_internal_notes"))
            assert count == 0


async def test_uploads_belong_to_their_partner(world) -> None:
    async with get_sessionmaker()() as session:
        await _as_partner(session, world["a"])
        rows = (await session.execute(sa.text("SELECT id FROM ticket_uploads"))).scalars().all()
        assert rows == [world["upload_a"]]


@pytest.mark.parametrize("target", ["a_hidden", "internal", "b_visible"])
async def test_partner_cannot_write_into_a_ticket_it_does_not_reach(world, target) -> None:
    async with get_sessionmaker()() as session:
        await _as_partner(session, world["a"])
        with pytest.raises(sa.exc.DBAPIError):
            await session.execute(
                sa.text(
                    "INSERT INTO ticket_messages (ticket_id, author_kind, author_actor, "
                    "author_name, body) VALUES (:t, 'partner', 'console:x', 'X', 'hola')"
                ),
                {"t": str(world[target])},
            )
            await session.flush()


async def test_partner_cannot_unhide_a_ticket(world) -> None:
    async with get_sessionmaker()() as session:
        await _as_partner(session, world["a"])
        result = await session.execute(
            sa.text("UPDATE tickets SET partner_visible = true WHERE id = :t"),
            {"t": str(world["a_hidden"])},
        )
        assert result.rowcount == 0


async def test_a_ticket_without_partner_never_matches_a_partner_policy(world) -> None:
    async with get_sessionmaker()() as session:
        await _as_partner(session, None)
        assert await session.scalar(sa.text("SELECT count(*) FROM tickets")) == 0
        for table in _CHILDREN:
            assert await session.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0, table


async def test_admin_policy_sees_everything(world) -> None:
    from nexus_api.core.partner_context import apply_admin_to_session

    async with get_sessionmaker()() as session, session.begin():
        await apply_admin_to_session(session)
        await session.execute(sa.text("SET LOCAL ROLE nexus_app"))
        tickets = set((await session.execute(sa.text("SELECT id FROM tickets"))).scalars().all())
        expected = {world[k] for k in ("a_visible", "a_hidden", "internal", "b_visible")}
        assert expected <= tickets
        notes = await session.scalar(sa.text("SELECT count(*) FROM ticket_internal_notes"))
        assert notes >= 4
