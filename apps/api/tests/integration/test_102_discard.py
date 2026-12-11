"""Spec 102 (requisitos 5.1, 5.2, 5.3 y 5.5, D5 a D7 y D10, T031): el cliente
sigue escribiendo mientras el agente piensa.

Por el despachador de verdad, con el ``checkpoint`` de verdad y un modelo de
mentira, contra la base:

1. llega un mensaje durante el turno y no hubo efecto: no se guarda nada,
   ``discard_streak`` sube a 1, ``{turn}:turn`` queda ``discarded`` con
   ``reason=new_message`` y el turno siguiente responde a los dos mensajes, con
   un id nuevo;
2. la edición o el borrado de un mensaje del turno descartan igual;
3. con un efecto hecho en el turno (una reserva, un cobro, un archivo, la
   escalada, un recordatorio o un traspaso), no se descarta;
4. el componente interactivo del propio turno no impide descartar;
5. con dos descartes seguidos, el tercero sale;
6. el contador vuelve a 0 al guardar una respuesta;
7. nada del borrador llega al cliente.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.runtime.dispatcher import accept_inbound, process_inbound, run_turn

from nexus_api.core.log_pipeline import capture_rendered
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Conversation, TurnEffect

from ._checkpoint_world import CheckpointPipeline
from ._turn_world import World, conversation_of, inbound_rows, make_world, outbound_rows

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

FIRST = "¿Tenéis hueco el martes?"
SECOND = "Y si no, el miércoles."


async def _set_streak(world: World, value: int) -> None:
    conv = await conversation_of(world)
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        await s.execute(
            sa.update(Conversation).where(Conversation.id == conv.id).values(discard_streak=value)
        )
        await s.commit()


async def _effects(world: World, like: str) -> list[TurnEffect]:
    sm = get_sessionmaker()
    async with sm() as s, tenant_scoped_session(s, world.tenant_id):
        rows = list(
            (await s.execute(sa.select(TurnEffect).where(TurnEffect.idempotency_key.like(like))))
            .scalars()
            .all()
        )
        for row in rows:
            s.expunge(row)
        return rows


async def _record(world: World, turn_id: uuid.UUID) -> dict[str, Any]:
    [row] = await _effects(world, f"{turn_id}:turn")
    return dict(row.result or {})


def _arrives(world: World, text: str = SECOND) -> Any:
    async def during(_: dict[str, Any]) -> None:
        await accept_inbound(world.event(text))

    return during


async def _first_turn(world: World, pipeline: CheckpointPipeline) -> tuple[dict[str, Any], Any]:
    with capture_rendered() as out:
        result = await process_inbound(world.event(FIRST, wamid="mid.martes"), pipeline=pipeline)
    return result, out.lines


def _done(lines: list[dict[str, Any]]) -> dict[str, Any]:
    [done] = [line for line in lines if line.get("event") == "pipeline.run.done"]
    return done


# ── 1 y 7: un mensaje nuevo, sin efecto ──────────────────────────────────────


async def test_a_new_message_mid_turn_discards_the_draft(db_session) -> None:
    world = await make_world(db_session)

    result, lines = await _first_turn(world, CheckpointPipeline(during=_arrives(world)))

    assert result.get("turn") == "discarded"
    assert await outbound_rows(world) == [], "nothing of the draft reaches the customer"
    assert await _effects(world, "%:reply:%") == []
    first, second = await inbound_rows(world)
    assert first.turn_id is None and second.turn_id is None, "both wait for the next turn"
    assert first.no_reply_reason is None, "a discard leaves no reason on the messages (D10)"
    assert (await conversation_of(world)).discard_streak == 1
    record = await _record(world, first.id)
    assert record["state"] == "discarded"
    assert record["reason"] == "new_message"
    done = _done(lines)
    assert (done["outcome"], done["reason"], done["streak"]) == ("discarded", "new_message", 1)


async def test_the_next_turn_answers_both_messages_with_a_new_id(db_session) -> None:
    world = await make_world(db_session)
    await _first_turn(world, CheckpointPipeline(during=_arrives(world)))
    conv = await conversation_of(world)
    retake = CheckpointPipeline(response="El martes a las cinco, o el miércoles a las once.")

    result = await run_turn(tenant_id=world.tenant_id, conversation_id=conv.id, pipeline=retake)

    first, second = await inbound_rows(world)
    assert first.turn_id is not None and first.turn_id == second.turn_id
    assert first.turn_id != first.id, "a retaken turn never reuses the discarded id"
    [state] = retake.calls
    assert FIRST in state["user_message"] and SECOND in state["user_message"]
    assert state["inbound_message_id"] == str(first.id)
    [reply] = await outbound_rows(world)
    assert reply.content.startswith("El martes")
    assert (await conversation_of(world)).discard_streak == 0
    assert (await _record(world, first.turn_id))["state"] == "done"
    assert (await _record(world, first.id))["state"] == "discarded", "the discard stays"
    assert result.get("turn") != "discarded"


# ── 2: una edición o un borrado del turno ────────────────────────────────────


async def test_an_edit_of_a_turn_message_discards_the_draft(db_session) -> None:
    world = await make_world(db_session)

    async def edit(_: dict[str, Any]) -> None:
        await accept_inbound(
            world.event(
                "¿Tenéis hueco el miércoles?",
                kind="edit",
                provider="meta_instagram",
                wamid="edit:mid.martes:1",
                details={"target_provider_id": "mid.martes", "num_edit": 1},
            )
        )

    result, lines = await _first_turn(world, CheckpointPipeline(during=edit))

    assert result.get("turn") == "discarded"
    assert await outbound_rows(world) == []
    assert _done(lines)["reason"] == "edit"
    conv = await conversation_of(world)
    retake = CheckpointPipeline()
    await run_turn(tenant_id=world.tenant_id, conversation_id=conv.id, pipeline=retake)
    [state] = retake.calls
    assert "miércoles" in state["user_message"] and "martes" not in state["user_message"]


async def test_a_delete_of_a_turn_message_discards_the_draft(db_session) -> None:
    world = await make_world(db_session)

    async def delete(_: dict[str, Any]) -> None:
        await accept_inbound(
            world.event(
                "",
                kind="delete",
                provider="meta_instagram",
                wamid="delete:mid.martes",
                details={"target_provider_id": "mid.martes"},
            )
        )

    result, lines = await _first_turn(world, CheckpointPipeline(during=delete))

    assert result.get("turn") == "discarded"
    assert await outbound_rows(world) == []
    assert _done(lines)["reason"] == "delete"
    conv = await conversation_of(world)
    nothing = await run_turn(
        tenant_id=world.tenant_id, conversation_id=conv.id, pipeline=CheckpointPipeline()
    )
    assert nothing.get("turn") == "none", "the deleted message has nothing left to answer"


# ── 3 y 4: lo que cuenta como efecto ─────────────────────────────────────────


@pytest.mark.parametrize(
    "extra",
    [
        {"tool_calls": [{"tool": "booking.create_appointment", "status": "ok"}]},
        {"tool_calls": [{"tool": "payment.charge", "status": "ok"}]},
        {"tool_calls": [{"tool": "notification.send_document", "status": "ok"}]},
        {"tool_calls": [{"tool": "escalate.escalate_to_human", "status": "ok"}]},
        {"tool_calls": [{"tool": "notification.schedule_reminder", "status": "ok"}]},
        {"turn_failure": {"kind": "handoff", "reason": "escalated", "detail": None}},
    ],
    ids=["booking", "charge", "file", "escalation", "reminder", "handoff"],
)
async def test_a_turn_with_an_effect_is_never_discarded(db_session, extra: dict[str, Any]) -> None:
    world = await make_world(db_session)
    tool_calls = extra.pop("tool_calls", None)

    result, lines = await _first_turn(
        world, CheckpointPipeline(during=_arrives(world), tool_calls=tool_calls, **extra)
    )

    assert result.get("turn") != "discarded"
    assert len(await outbound_rows(world)) == 1
    assert (await conversation_of(world)).discard_streak == 0
    assert _done(lines)["outcome"] != "discarded"


async def test_a_failed_write_is_not_an_effect(db_session) -> None:
    world = await make_world(db_session)

    result, _ = await _first_turn(
        world,
        CheckpointPipeline(
            during=_arrives(world),
            tool_calls=[{"tool": "booking.create_appointment", "status": "error"}],
        ),
    )

    assert result.get("turn") == "discarded"


async def test_the_turns_own_interactive_does_not_prevent_the_discard(db_session) -> None:
    world = await make_world(db_session)
    buttons = {
        "body": "¿Qué día te va mejor?",
        "buttons": [{"id": "mar", "title": "Martes"}, {"id": "mie", "title": "Miércoles"}],
    }

    result, _ = await _first_turn(
        world,
        CheckpointPipeline(
            during=_arrives(world),
            tool_calls=[{"tool": "response.send_interactive", "status": "ok"}],
            interactive_payload=buttons,
        ),
    )

    assert result.get("turn") == "discarded"
    assert await outbound_rows(world) == []


# ── 5 y 6: el contador ───────────────────────────────────────────────────────


async def test_after_two_discards_in_a_row_the_third_goes_out(db_session) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event(FIRST))
    await _set_streak(world, 2)
    conv = await conversation_of(world)

    with capture_rendered() as out:
        result = await run_turn(
            tenant_id=world.tenant_id,
            conversation_id=conv.id,
            pipeline=CheckpointPipeline(during=_arrives(world)),
        )

    assert result.get("turn") != "discarded"
    assert len(await outbound_rows(world)) == 1
    assert (await conversation_of(world)).discard_streak == 0
    assert _done(out.lines)["outcome"] == "replied"


async def test_saving_a_reply_puts_the_counter_back_to_zero(db_session) -> None:
    world = await make_world(db_session)
    await accept_inbound(world.event(FIRST))
    await _set_streak(world, 1)
    conv = await conversation_of(world)

    await run_turn(
        tenant_id=world.tenant_id, conversation_id=conv.id, pipeline=CheckpointPipeline()
    )

    assert len(await outbound_rows(world)) == 1
    assert (await conversation_of(world)).discard_streak == 0
