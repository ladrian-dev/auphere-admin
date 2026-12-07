"""El arnés de turnos de la spec 096 hace lo que dice (T016, checkpoint).

Es el control positivo de T017, T018 y T028: si el arnés no procesara los
turnos, esas pruebas pasarían sin mirar nada. Aquí se comprueba que cada
entrada, de cada canal y de los dos negocios, se guarda, pasa por el modelo y
sale por su canal, por los dos caminos del consumidor (con ventana, el de
producción, y sin ella), y que sus líneas quedan en su tramo.
"""

from __future__ import annotations

import pytest

from ._turn_world import (
    PROVIDER,
    entry,
    instagram,
    make_shops,
    messenger,
    run_turns,
    whatsapp_both,
    whatsapp_bsuid,
    whatsapp_phone,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

PEOPLE = (whatsapp_phone, whatsapp_bsuid, whatsapp_both, instagram, messenger)


@pytest.mark.parametrize("window_ms", [3000, 0], ids=["con-ventana", "sin-ventana"])
async def test_every_channel_of_both_shops_gets_its_turn_and_its_reply(
    db_session, fake_redis, window_ms: int
) -> None:
    a, b = await make_shops(db_session)
    batch = [entry(shop, make()) for make in PEOPLE for shop in (a, b)]

    turns = await run_turns(fake_redis, batch, window_ms=window_ms)

    assert [acked for _, acked in turns.handled] == [True] * len(batch)
    answers = [c for c in turns.wire.calls if (c.get("metadata") or {}).get("role") != "classify"]
    assert len(answers) >= len(batch), "cada turno llama al modelo para contestar"
    for e in batch:
        sent = turns.adapters[PROVIDER[e.person.channel]].sent
        to_person = [s for s in sent if e.person.user_id in str(s)]
        assert len(to_person) == 1, (e.person, sent)
    kinds = {s.kind for s in turns.segments}
    assert kinds == ({"entry", "turn", "deliver"} if window_ms else {"entry", "deliver"})
    assert turns.lines, "la cadena de logs escribió algo"
    for seg in turns.segments:
        if seg.kind == "deliver":
            assert turns.lines_in(seg), "el envío deja su línea"
