"""Ningún log lleva el identificador del cliente final en claro (spec 096, T017).

Requisitos 1.1, 1.2, 1.3, 1.5, 1.8, 8.1 y 8.4. Turnos de verdad por el
consumidor y el despachador (arnés de T016), de los dos negocios y de cada
canal: WhatsApp con teléfono, con BSUID solo y con los dos, Instagram y
Messenger. Se lee la **salida renderizada** de la cadena real, también la de
``logging`` estándar.

- Ningún identificador en claro: ni entero, ni sin ``+``, ni sus últimos 8
  dígitos; ningún ``wamid.`` en claro.
- Cada persona lleva siempre el mismo seudónimo, en todas sus líneas y en dos
  turnos suyos (escenario 1.2); dos personas del mismo negocio, distintos
  (escenario 1.3).
- ``thread_id``: lo que va detrás de ``:user:`` es el seudónimo.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from nexus_api.core.log_pipeline import pseudonym

from ._turn_world import (
    Entry,
    Person,
    Turns,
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

PSEUDONYM = re.compile(r"p_[0-9a-f]{16}")
WAMID = re.compile(r"wamid\.[A-Za-z0-9+/=_-]{8,}")
USER_SEGMENT = re.compile(r":user:([^:\s\"',}\]]+)")
#: Lo que se quita antes de buscar 8 dígitos sueltos: UUID, seudónimos y
#: hexadecimales largos (ids de traza o de turno), que por azar pueden llevar
#: los 8 dígitos de alguien sin ser suyos.
NOISE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|p_[0-9a-f]{16}"
    r"|(?<![0-9A-Za-z])[0-9a-f]{16,}(?![0-9A-Za-z])"
)
#: Los campos que identifican a la persona (``data-model.md`` §1, sin los de
#: mensaje, que tienen su propio seudónimo).
PERSON_FIELDS = (
    "recipient",
    "to",
    "phone",
    "user_id",
    "wa_id",
    "psid",
    "igsid",
    "open_id",
    "sender_id",
    "customer_identifier",
)


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _person_values(line: dict[str, Any]) -> list[str]:
    """Lo que en una línea dice quién es la persona."""
    out: list[str] = []
    for name in PERSON_FIELDS:
        value = line.get(name)
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            out.extend(v for v in value if isinstance(v, str))
    out.extend(USER_SEGMENT.findall(str(line)))
    return out


def _segments_of(turns: Turns, batch: list[Entry], person: Person) -> list[dict[str, Any]]:
    """Las líneas de los tramos de entrada y turno de la persona. Con
    ``slots=1`` y sin ventana, cada entrada es un tramo y lleva su turno."""
    lines: list[dict[str, Any]] = []
    entries = [s for s in turns.segments if s.kind == "entry"]
    for seg, (handled, _) in zip(entries, turns.handled, strict=True):
        if handled.person == person:
            lines.extend(turns.lines_in(seg))
    assert any(e.person == person for e in batch)
    return lines


def _assert_nothing_in_the_clear(turns: Turns, people: list[Person]) -> None:
    text = turns.text
    assert not WAMID.search(text), WAMID.search(text)
    quiet = NOISE.sub("", text)
    for person in people:
        for ident in person.identifiers:
            assert ident not in text, f"{ident} en claro"
            digits = _digits(ident)
            assert digits not in quiet, f"{ident} sin prefijo, en claro"
            assert digits[-8:] not in quiet, f"los últimos 8 dígitos de {ident}, en claro"


async def test_no_customer_identifier_reaches_any_line(db_session, fake_redis) -> None:
    a, b = await make_shops(db_session)
    people_a = [whatsapp_phone(), whatsapp_bsuid(), whatsapp_both(), instagram(), messenger()]
    people_b = [whatsapp_phone(), instagram()]
    batch = [entry(a, p) for p in people_a] + [entry(b, p) for p in people_b]

    turns = await run_turns(fake_redis, batch)

    assert [acked for _, acked in turns.handled] == [True] * len(batch)
    _assert_nothing_in_the_clear(turns, people_a + people_b)
    for line in turns.lines:
        thread = line.get("thread_id")
        if isinstance(thread, str) and ":user:" in thread:
            assert PSEUDONYM.fullmatch(thread.rsplit(":user:", 1)[1]), thread


async def test_each_person_keeps_one_pseudonym_and_two_people_get_two(
    db_session, fake_redis
) -> None:
    a, _ = await make_shops(db_session)
    ana, bea = whatsapp_phone(), whatsapp_phone()
    first = [entry(a, ana), entry(a, bea)]
    again = [entry(a, ana, "¿y el sábado?")]

    # Sin ventana y por un solo ``_slot_worker``: cada entrada es su turno y
    # su tramo de salida.
    one = await run_turns(fake_redis, first, window_ms=0)
    two = await run_turns(fake_redis, again, window_ms=0)

    for turns in (one, two):
        _assert_nothing_in_the_clear(turns, [ana, bea])
    p_ana, p_bea = pseudonym(ana.user_id), pseudonym(bea.user_id)
    assert PSEUDONYM.fullmatch(p_ana)
    assert p_ana != p_bea, "escenario 1.3"

    seen: dict[str, set[str]] = {}
    for turns, batch in ((one, first), (two, again)):
        for person in {e.person for e in batch}:
            values = {
                v for line in _segments_of(turns, batch, person) for v in _person_values(line)
            }
            seen.setdefault(person.user_id, set()).update(values)
            assert values, f"ninguna línea de {person} dice quién es: el arnés no la vio"
    assert seen[ana.user_id] == {p_ana}, "escenario 1.2: un solo seudónimo en dos turnos"
    assert seen[bea.user_id] == {p_bea}
